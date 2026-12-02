"""用真实图跑一次 astream，看清每个节点吐出什么。不写网页"""
import asyncio
import sys

sys.stdout.reconfigure(encoding='utf-8')

from labs.research_v1 import app

INIT = {
    "topic": "LangGraph 怎么用",
    "sub_questions": [],
    "idx": 0,
    "notes": [],
    "report": "",
    "sufficient": False,
}

async def main():
    async for chunk in app.astream(INIT, stream_mode="updates"):
        for node, delta in chunk.items():
            if delta is None:
                print(f"[{node}] -> None")
                continue
            keys = list(delta)
            brief = {k: (f"<{len(delta[k])} 项>" if isinstance(delta[k], (list, str)) else delta[k])
                     for k in keys}
            print(f"[{node}] 返回 {keys}  摘要 {brief}")


asyncio.run(main())