import os
import requests
from dotenv import load_dotenv

load_dotenv()

KEY = os.getenv("TAVILY_API_KEY")


def web_search(q, n=5):
    r = requests.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {KEY}"},
        json={"query": q, "max_results": n, "search_depth": "basic"},
        timeout=20,
    )
    r.raise_for_status()
    return r.json()


if __name__ == "__main__":
    data = web_search("asdkjfhaskjdfh")

    print("顶层字段:", list(data.keys()))
    print("结果条数:", len(data["results"]))
    print()

    for i, item in enumerate(data["results"], 1):
        print(f"[{i}] {item['title']}")
        print("    url  :", item["url"])
        print("    score:", item.get("score", "无"))      # ← 不是每条都有 score
        print("    正文 :", item["content"][:120].replace("\n", " "))
        print([round(x["score"], 3) for x in data["results"]])