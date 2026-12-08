import json
import operator
import os
import re
import time
import requests
from pathlib import Path
from typing import TypedDict, Annotated, Literal
from urllib.parse import urlparse

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langgraph.graph import StateGraph, START, END

import kb_manager
from search_docs import search, MAX_DISTANCE

load_dotenv()

N_SUB = 3
MAX_NOTES_PER_Q = 3
PAGE_HEADER = re.compile(r"^\s*-\s*\d+\s*-\s*")   # 去掉 "- 18 - " 这类页眉
NOTES_DIR = Path(os.getenv("NOTES_DIR") or "./notes")
SOURCE = "web"
KEY = os.getenv("TAVILY_API_KEY")

llm = ChatOpenAI(
    model="deepseek-chat",
    base_url="https://api.deepseek.com",
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    temperature=0,
)

SYS_PLAN = ('你是检索规划器。把用户给的主题拆成 3 个来自不同角度的检索短句，'
            '例如：适用范围 / 具体标准 / 申请流程或例外。每句不超过 20 字。'
            '每个短句必须保留主题里的专有名词和限定词（机构名、产品名、技术名、年份、编程语言），'
            '不能替换成「适用场景」「主流方案」「选型」这类脱离主题就看不懂的泛词。'
            '反例：主题是「Python 数据可视化库怎么选」时，不要输出「适用场景对比」，'
            '要输出「Python 数据可视化库适用场景」。'
            '只输出 JSON 数组，不要解释、不要代码围栏。')

SYS_WRITE = ('你是资料整理助手。只根据给定的资料片段写报告。'
             '每条结论后面用 [编号] 标注来源，编号必须来自片段开头的编号，不要自己编。'
             '不要写 URL、页码或标题。'
             '资料里没有的内容不要补，片段不完整时只写能读出的部分，其余写「资料未涉及」。')



class ResearchState(TypedDict):
    topic: str
    sub_questions: list
    idx: int
    notes: Annotated[list, operator.add]
    report: str
    sufficient: bool

SYS_JUDGE = ('你是资料审核员。判断给定资料是否足以回答用户主题。'
             '只有当资料直接包含回答主题所需的关键信息时才答 YES；'
             '资料只是提到了相关词、或者需要靠常识推测补全的，一律答 NO。'
             '只输出 YES 或 NO，不要解释、不要标点、不要换行。')


def check(state: ResearchState) -> dict:
    if not state["notes"]:
        print("  [check] 没有笔记，直接判不足")
        return {"sufficient": False}

    material = "\n\n".join(n["text"] for n in state["notes"])
    r = llm.invoke([
        ("system", SYS_JUDGE),
        ("user", f"主题：{state['topic']}\n\n资料：\n{material}"),
    ])
    verdict = r.content.strip().upper()
    ok = verdict.startswith("YES")
    print(f"  [check] {len(state['notes'])} 条笔记 -> {'YES' if ok else 'NO'}"
          f"（模型回：{verdict[:20]!r}）")
    return {"sufficient": ok}


def route_after_check(state: ResearchState) -> Literal["write", "refuse"]:
    return "write" if state["sufficient"] else "refuse"


def refuse(state: ResearchState):
    report = (f"# {state['topic']}\n\n"
              "资料不足，未生成报告。\n\n"
              f"- 检索到 {len(state['notes'])} 条资料，但无法支撑该主题\n"
              "- 建议换个更具体的问法，或换一个知识库覆盖得到的方向\n")
    path = save_report(state["topic"], report)
    print(f"  [refuse] 资料不足，已写入 {path}")
    return {"report": report}

def clip(text: str, limit: int = 600) -> str:
    """截到 limit 以内，且不在句子中间断开。"""
    text = text.strip()
    if len(text) <= limit:
        return text

    head = text[:limit]
    cut = max(head.rfind(p) for p in "。！？；")   # 每个不在就返回 -1，max 取最靠右的那个
    if cut >= 0:
        head = head[:cut + 1]                     # +1 是把这个标点留下
    return head.strip()


TAIL_SEP = re.compile(r"[\s|｜\-—–:：,，、]+$")   # 标题尾部的分隔符，如 "xxx | " "xxx - "
CUT_AT = " 　|｜、，,：:・-—"                      # 允许断开的字符，找最靠右的一个


def short_source(src: str, title_max: int = 28) -> str:
    """把 "标题 · https://很长的/百分号编码路径" 压成 "标题 · 域名"。

    前端用 textContent 直接显示纯文本，不解析 Markdown，
    所以 URL 越长越难看，只留域名足够让读者判断来源。
    """
    title, sep, url = src.rpartition(" · ")
    if not sep:                       # 本地笔记的 "第 3 页" 没有 · ，原样返回
        return src

    title = TAIL_SEP.sub("", title.strip())   # 先去掉 "标题 | " 这种尾巴
    if len(title) > title_max:
        title = title[:title_max]
        cut = max(title.rfind(c) for c in CUT_AT)
        if cut >= title_max * 0.6:            # 断点太靠前就宁可硬切
            title = title[:cut]
        title = TAIL_SEP.sub("", title) + "…"

    if "://" not in url:
        url = "http://" + url
    host = urlparse(url).netloc or url
    return f"{title} · {host}"


def add_references(report: str, notes: list) -> str:
    """在报告末尾追加「## 参考来源」，只列正文真正引用到的编号。"""
    used = sorted({int(x) for x in re.findall(r"\[(\d+)\]", report)})
    if not used:
        return report

    lines = []
    for i in used:
        if 1 <= i <= len(notes):
            lines.append(f"[{i}] {short_source(notes[i - 1]['source'])}")
        else:
            print(f"  [ref] 警告：正文引用了不存在的编号 [{i}]（共 {len(notes)} 条）")
            lines.append(f"[{i}] （编号越界）")

    return report.rstrip() + "\n\n## 参考来源\n\n" + "\n".join(lines) + "\n"


def web_search(q, n=5):
    """联网搜索。返回 [{"q","source","text","score"}, ...]，失败返回 []。"""
    try:
        r = requests.post(
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {KEY}"},
            json={"query": q, "max_results": n, "search_depth": "basic"},
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
    except requests.RequestException as e:
        print(f"  [search] 联网失败：{e}")
        return []

    notes = []
    for item in data.get("results", []):
        text = clip(item.get("content", ""))
        if len(text) < 30:
            continue
        notes.append({
            "q": q,
            "source": f"{item.get('title', '无标题')} · {item.get('url', '')}",
            "text": text,
            "score": item.get("score", 0),
        })
    return notes

def local_search(q, n=5):
    hits = search(kb_manager.get_collection(), q, n=n)
    if not hits:
        return []
    if hits[0][1] > MAX_DISTANCE:
        print(f"  [search] 最近距离 {hits[0][1]:.3f} > {MAX_DISTANCE}，判未命中")
        return []
    notes = []
    for doc, d, m in hits:
        text = clip(PAGE_HEADER.sub("", doc))
        if len(text) < 30:
            continue
        notes.append({
            "q": q,
            "source": f"第 {m.get('page')} 页",
            "text": text,
            "score": round(d, 3),
        })
    return notes

def keep_topic(topic: str, sub: str) -> str:
    """子问题丢了主题里的英文/数字限定词时，把主题拼回去兜底。

    prompt 约束不可靠（模型仍可能输出「适用场景对比」这种泛词），
    这里做一层代码检查：主题里出现的英文词和年份，必须能在子问题里找到，
    找不到就说明限定词被丢了，直接把主题拼到前面。
    """
    keys = re.findall(r"[A-Za-z][A-Za-z0-9\.\+#]*|\d{4}", topic)
    if not keys:                       # 纯中文主题（如「安庆师范大学…」）交给 prompt
        return sub
    low = sub.lower()
    if all(k.lower() in low for k in keys):
        return sub
    return f"{topic} {sub}"


def plan(state: ResearchState):
    r = llm.invoke([("system", SYS_PLAN), ("user", state["topic"])])
    try:
        subs = json.loads(r.content)
        if not isinstance(subs, list):
            raise ValueError("不是数组")
    except Exception:
        subs = [state["topic"]]

    subs = [str(s) for s in subs][:N_SUB]
    subs = [keep_topic(state["topic"], s) for s in subs]
    print(f" [plan] 拆出 {len(subs)} 个问题： {subs}")
    return {"sub_questions": subs, "idx": 0}

def search_one(state: ResearchState):
    q = state["sub_questions"][state["idx"]]
    raw = local_search(q) if SOURCE == "local" else web_search(q)

    seen = {(n["source"], n["text"][:40]) for n in state["notes"]}
    notes = []
    for item in raw:
        if len(notes) >= MAX_NOTES_PER_Q:
            break
        key = (item["source"], item["text"][:40])
        if key in seen:
            continue
        seen.add(key)
        notes.append(item)

    if notes:
        print(f"  [search] idx={state['idx']} 查：{q}  命中 {len(notes)} 条"
              f"（首条 {round(notes[0]['score'], 3)}）")
    else:
        print(f"  [search] idx={state['idx']} 查：{q}  未命中")
    return {"idx": state["idx"] + 1, "notes": notes}


def after_search(state: ResearchState) -> Literal["search", "write"]:
    if state["idx"] < len(state["sub_questions"]):
        return "search"
    return "write"

def save_report(topic, text):
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r'[\\/:*?"<>|]', "_", topic).strip()[:40] or "note"
    stamp = time.strftime("%Y%m%d-%H%M%S")   # 时间戳前缀：同名主题不再互相覆盖
    path = NOTES_DIR / f"{stamp}-{safe}.md"
    i = 2
    while path.exists():                     # 同一秒内跑两次（如重复点击）也不覆盖
        path = NOTES_DIR / f"{stamp}-{safe}-{i}.md"
        i += 1
    path.write_text(text, encoding="utf-8")
    return path

def write(state: ResearchState):
    print(f"  [write] 收到 {len(state['notes'])} 条笔记")
    if not state["notes"]:
        report = f"# {state['topic']}\n\n没有检索到相关资料"
        path = save_report(state["topic"], report)
        print(f"  [write] 无资料，已写入 {path}")
        return {"report": report}

    blocks = [
        f"[{i}] 来源：{n['source']}（子问题：{n['q']}）\n{n['text']}"
        for i, n in enumerate(state["notes"], 1)
    ]

    material = "\n\n".join(blocks)

    prompt = (
        f"资料片段（共 {len(state['notes'])} 条，每条开头标注来源）：\n\n{material}\n\n"
        f"请写一份关于「{state['topic']}」的 Markdown 报告，要求：\n"
        "1. 用 `# 主题` 开头，下面一段 2-3 句的概述\n"
        "2. 按子问题分节，每节用 `## 子问题` 做标题\n"
        "3. 每条结论后面用 [编号] 标注来源，编号必须来自片段开头的编号，不要自己编，不要写 URL、页码或标题\n"
        "4. 资料没覆盖到的部分写「资料未涉及」，不要用常识补"
    )

    print(f"  [write] 资料 {len(material)} 字，调用模型写报告…")
    r = llm.invoke([("system", SYS_WRITE), ("user", prompt)])
    report = add_references(r.content, state["notes"])

    path = save_report(state["topic"], report)
    print(f"  [write] 写到 {path}，{len(report)} 字")
    return {"report": report}

g = StateGraph(ResearchState)
g.add_node("plan", plan)
g.add_node("search_one", search_one)
g.add_node("check", check)
g.add_node("refuse", refuse)
g.add_node("write", write)
g.add_edge(START, "plan")
g.add_edge("plan", "search_one")
g.add_conditional_edges("search_one", after_search, {"search": "search_one", "write": "check"})
g.add_conditional_edges("check", route_after_check, {"write": "write", "refuse": "refuse"})
g.add_edge("refuse", END)
g.add_edge("write", END)

app = g.compile()


if __name__ == "__main__":
    out = app.invoke({
        "topic": "LangGragh怎么用",
        "sub_questions": [],
        "idx": 0,
        "notes": [],
        "report": "",
    })
    print("--- 最终 ---")
    print("idx =", out["idx"], "| notes =", len(out["notes"]))