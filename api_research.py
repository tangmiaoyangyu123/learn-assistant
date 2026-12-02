import asyncio, json, time
from fastapi import FastAPI
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field
from labs.research_v1 import app  as graph

api = FastAPI(title="研究助手")

class ResearchRequest(BaseModel):
    topic: str =  Field(min_length=2, max_length=80)

NODE_LABEL = {
    "plan": "拆解问题",
    "search_one": "检索",
    "check": "判断资料是否够用",
    "write": "写报告",
    "refuse": "资料不足",
}

@api.get("/research")
def page():
    return FileResponse("static/research.html")

def sse(event: str, obj: dict) -> str:
    """拼一条 SSE 记录。两个 \n 是必须的，缺一个前端就收不到。"""
    return f"event: {event}\ndata: {json.dumps(obj, ensure_ascii=False)}\n\n"

@api.post("/research/stream")
async def research_stream(req: ResearchRequest):
    async def event_gen():
        t0 = time.perf_counter()
        state = {
            "topic": req.topic,
            "sub_questions": [],
            "idx": 0,
            "notes": [],
            "report": "",
            "sufficient": False,
        }
        subs: list = []
        report = ""
        notes_n = 0

        try:
            async for chunk in graph.astream(state, stream_mode="updates"):
                for node, delta in chunk.items():
                    if delta is None:
                        continue

                    if node == "plan":
                        subs = delta["sub_questions"]
                        label = f"拆出 {len(subs)} 个子问题"
                        detail = subs

                    elif node == "search_one":
                        q = subs[delta["idx"] - 1]
                        hit = len(delta["notes"])
                        notes_n += hit
                        label = f"检索 {delta['idx']}/{len(subs)}：{q}"
                        if hit:
                            detail = {"q": q, "hit": hit,
                                      "score": round(delta["notes"][0]["score"], 3)}
                        else:
                            detail = {"q": q, "hit": 0}

                    elif node == "check":
                        ok = delta["sufficient"]
                        label = f"判断资料（{notes_n} 条）：{'够用' if ok else '不足'}"
                        detail = {"sufficient": ok, "notes": notes_n}


                    elif node in ("write", "refuse"):
                        report = delta["report"]
                        label = (f"写报告（{len(report)} 字）" if node == "write"
                                 else "资料不足，未生成报告")
                        detail = {"chars": len(report)}

                    else:
                        continue

                    yield sse("step", {"node": node, "label": label, "detail": detail})

            yield sse("done", {
                "report": report,
                "elapsed": round(time.perf_counter() - t0, 1),
                "notes": notes_n,
            })
        except Exception as e:
            print(f"  [api] 出错：{type(e).__name__}: {e}")
            yield sse("error", {"message": f"{type(e).__name__}: {e}"})
    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )