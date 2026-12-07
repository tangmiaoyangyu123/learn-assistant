import time

from labs.research_v1 import app


TOPICS = [
    "LangGraph 条件边怎么用",
    "安庆师范大学综合测评加分规则",
    "RAG 和微调的区别",
    "2026 年国产大模型价格对比",
    "Python 数据可视化库怎么选",
]


def run_one(topic: str) -> dict:
    """跑一个主题，返回统计信息。"""
    t0 = time.perf_counter()
    out = app.invoke({
        "topic": topic,
        "sub_questions": [],
        "idx": 0,
        "notes": [],
        "report": "",
    })
    elapsed = time.perf_counter() - t0

    return {
        "topic": topic,
        "subs": len(out["sub_questions"]),
        "n_notes": len(out["notes"]),
        "scores": [round(n["score"], 3) for n in out["notes"]],
        "sufficient": out["sufficient"],
        "chars": len(out["report"]),
        "elapsed": elapsed,
    }


def main():
    print(f"{'主题':<30}{'子问题':>8}{'笔记':>6}{'首条score':>12}{'check':>8}{'字数':>8}{'耗时':>9}")
    print("-" * 84)
    for topic in TOPICS:
        r = run_one(topic)
        score = f"{r['scores'][0]:.3f}" if r["scores"] else "-"
        check = "YES" if r["sufficient"] else "NO"
        print(
            f"{r['topic']:<30}{r['subs']:>8}{r['n_notes']:>6}"
            f"{score:>12}{check:>8}{r['chars']:>8}{r['elapsed']:>8.1f}s",
            flush=True,
        )


if __name__ == "__main__":
    main()
