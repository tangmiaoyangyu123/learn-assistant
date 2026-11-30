import json
import operator
import os
import re
from pathlib import Path
from typing import TypedDict, Annotated, Literal

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langgraph.graph import StateGraph, START, END

import kb_manager
from search_docs import search, MAX_DISTANCE

load_dotenv()

N_SUB = 3
MAX_NOTES_PER_Q = 3
PAGE_HEADER = re.compile(r"^\s*-\s*\d+\s*-\s*")   # 去掉 "- 18 - " 这类页眉
NOTES_DIR = Path(r"D:\workbuddy_data\notes")

llm = ChatOpenAI(
    model="deepseek-chat",
    base_url="https://api.deepseek.com",
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    temperature=0,
)

SYS_PLAN = ('你是检索规划器。把用户给的主题拆成 3 个来自不同角度的检索短句，'
            '例如：适用范围 / 具体标准 / 申请流程或例外。每句不超过 15 字。'
            '只输出 JSON 数组，不要解释、不要代码围栏。')

SYS_WRITE = ('你是资料整理助手。只根据给定的资料片段写报告，每条结论后面用'
             '（第 N 页）标注来源。资料里没有的内容不要补，片段不完整时只写'
             '能读出的部分，其余写「资料未涉及」。')


class ResearchState(TypedDict):
    topic: str
    sub_questions: list
    idx: int
    notes: Annotated[list, operator.add]
    report: str

def plan(state: ResearchState):
    r = llm.invoke([("system", SYS_PLAN), ("user", state["topic"])])
    try:
        subs = json.loads(r.content)
        if not isinstance(subs, list):
            raise ValueError("不是数组")
    except Exception:
        subs = [state["topic"]]

    subs = [str(s) for s in subs][:N_SUB]
    print(f" [plan] 拆出 {len(subs)} 个问题： {subs}")
    return {"sub_questions": subs, "idx": 0}

def search_one(state: ResearchState):
    q = state["sub_questions"][state["idx"]]
    hits = search(kb_manager.get_collection(), q, n=5)

    if not hits or hits[0][1] > MAX_DISTANCE:
        print(f"  [search] idx={state['idx']} 查：{q}  未命中"
              f"（最近 {hits[0][1] if hits else 'N/A'}）")
        return {"idx": state["idx"] + 1, "notes": []}
    seen = {(n["page"], n["text"][:40]) for n in state["notes"]}
    notes = []
    for doc, d, m in hits:
        if len(notes) >= MAX_NOTES_PER_Q:
            break
        text = PAGE_HEADER.sub("", doc).strip()[:400]
        if len(text) < 30:
            continue
        key = (m.get("page"), text[:40])
        if key in seen:
            continue
        seen.add(key)
        notes.append({"q": q, "page": m.get("page"), "distance": round(d, 3), "text": text})
    print(f"  [search] idx={state['idx']} 查：{q}  命中 {len(notes)} 条"
          f"（最近 {hits[0][1]:.3f}）")
    return {"idx": state["idx"] + 1, "notes": notes}

def after_search(state: ResearchState) -> Literal["search", "write"]:
    if state["idx"] < len(state["sub_questions"]):
        return "search"
    return "write"

def save_report(topic, text):
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r'[\\/:*?"<>|]', "_", topic).strip()[:40] or "note"
    path = NOTES_DIR / f"{safe}.md"
    path.write_text(text, encoding="utf-8")
    return path

def write(state: ResearchState):
    print(f"  [write] 收到 {len(state['notes'])} 条笔记")
    if not state["notes"]:
        report = f"# {state['topic']}\n\n知识库中没有相关资料。"
        path = save_report(state["topic"], report)
        print(f"  [write] 无资料，已写入 {path}")
        return {"report": report}

    blocks = [
        f"[{i}] 第 {n['page']} 页（子问题：{n['q']}）\n{n['text']}"
        for i, n in enumerate(state["notes"], 1)
    ]
    material = "\n\n".join(blocks)

    prompt = (
        f"资料片段（共 {len(state['notes'])} 条，每条标注页码）：\n\n{material}\n\n"
        f"请写一份关于「{state['topic']}」的 Markdown 报告，要求：\n"
        "1. 用 `# 主题` 开头，下面一段 2-3 句的概述\n"
        "2. 按子问题分节，每节用 `## 子问题` 做标题\n"
        "3. 每条结论后面标注（第 N 页）\n"
        "4. 资料没覆盖到的部分写「资料未涉及」，不要用常识补"
    )

    print(f"  [write] 资料 {len(material)} 字，调用模型写报告…")
    r = llm.invoke([("system", SYS_WRITE), ("user", prompt)])
    report = r.content

    path = save_report(state["topic"], report)
    print(f"  [write] 写到 {path}，{len(report)} 字")
    return {"report": report}


g = StateGraph(ResearchState)
g.add_node("plan", plan)
g.add_node("search_one", search_one)
g.add_node("write", write)
g.add_edge(START, "plan")
g.add_edge("plan", "search_one")
g.add_conditional_edges("search_one", after_search, {"search": "search_one", "write": "write"})
g.add_edge("write", END)

app = g.compile()


if __name__ == "__main__":
    out = app.invoke({
        "topic": "我校的奖学金由哪个银行代发",
        "sub_questions": [],
        "idx": 0,
        "notes": [],
        "report": "",
    })
    print("--- 最终 ---")
    print("idx =", out["idx"], "| notes =", len(out["notes"]))