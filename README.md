# 12 周 AI 应用开发学习仓库

大二自学，从调用 API 到做出能部署的服务。当前主项目：**自动研究助手**——
给一个主题，自动拆问题、联网检索、判断资料够不够，够就写带引用的报告。

> 第 10 周已完成，服务已容器化部署。

![研究助手首页](docs/images/research-home.png)

![流式过程](docs/images/research-streaming.png)

![带引用的报告](docs/images/research-report.png)

---

## 快速开始

### 前置准备

**① 下载中文向量模型**（24 MB，不进 git）

从 [Xenova/bge-small-zh-v1.5](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/main) 下载三个文件，放到 `models/bge-small-zh-onnx/`：

```
models/bge-small-zh-onnx/
├── model_quantized.onnx    23 MB   ← 在 onnx/ 子目录里
├── tokenizer.json          429 KB
└── config.json             716 B
```

访问不了 huggingface.co 时，把域名换成 [hf-mirror.com](https://hf-mirror.com/Xenova/bge-small-zh-v1.5/tree/main)，路径完全一样。

**② 配置 API Key**

```bash
copy .env.example .env      # Windows
cp .env.example .env        # macOS / Linux
```

打开 `.env`，两个 key 都要填：

| 变量 | 从哪申请 | 不填会怎样 |
|---|---|---|
| `DEEPSEEK_API_KEY` | [platform.deepseek.com](https://platform.deepseek.com) | 启动即报 `api_key client option must be set` |
| `TAVILY_API_KEY` | [app.tavily.com](https://app.tavily.com) | 检索节点抛异常，前端只看到 `event: error` |

`.env` 已在 `.gitignore` 里，不会被提交。

### 启动

**方式 A：Docker（推荐）**

```bash
docker compose up -d --build
```

第一次必须带 `--build`，它会执行 `pip install`，大约 2~5 分钟。
之后：
- 只改前端 `static/*.html` → 刷新浏览器即可，不用重建
- 改了 `.py` 或是 `Dockerfile` → 必须重新 `docker compose up -d --build`

```bash
docker compose ps              # 状态要是 Up
docker logs research-app       # 看启动日志
```

日志出现 `Uvicorn running on http://0.0.0.0:8011` 才算起来。

**方式 B：本地运行（改代码更快）**

```bash
pip install -r requirements.txt
python -m uvicorn api_research:api --reload --port 8011
```

需要 Python 3.11+。本地方式同样要求模型已就位、`.env` 已填好。

### 访问

浏览器打开：

```
http://localhost:8011/research
```

**必须带 `/research`。** 根路径 `http://localhost:8011` 会返回 404，因为服务只注册了 `/research` 这一个页面路由。

输入一个主题，比如 `LangGraph 条件边怎么用`，页面会依次显示：

1. 拆出 3 个子问题
2. 检索 1/3、2/3、3/3
3. 判断资料（N 条）：够用 / 不足
4. 写报告（×××× 字）

资料不足时不会硬撑，会直接拒答并说明原因。

部署到服务器后，把 `localhost` 换成公网 IP 即可：`http://<你的公网IP>:8011/research`。

---

## 项目一览

| # | 项目 | 周次 | 关键技术 | 状态 |
|---|---|---|---|---|
| 5 | **自动研究助手** | 8-10 | LangGraph / Tavily / gate 判断 / 引用编号 | ✅ 当前 |
| 4 | 本地知识库问答服务 | 5-7 | FastAPI / SSE 流式 / Docker Compose | 可运行 |
| 3 | PDF 问答助手 V1 | 4 | RAG 全链路 / Gradio / pypdf 解析 | 归档 |
| 2 | 本地文档搜索 Demo | 3 | chromadb / 中文 embedding / 切分参数 | 可运行 |
| 1 | 命令行 AI 学习助手 | 1-2 | openai SDK / 流式输出 / 多轮记忆 | 可运行 |

当前主项目是第 5 个，下面有完整拆解；其余四个压缩在「历史版本」里。

---

## 当前项目：自动研究助手（第 8-10 周）

### 一次请求的完整链路

输入一个主题，图按这个顺序走：

```
START
  |
  v
plan ---------- 拆成 3 个子问题
  |
  v
search_one ---- 联网检索一个子问题
  |  ^
  |  +---------- 还有子问题没查完，回到自己
  v
check --------- 判断资料够不够回答
  |
  +--- 够 -----> write ---- 写报告，正文标 [n]，文末列来源
  |
  +--- 不够 ---> refuse --- 直接拒答，不编内容
```

`search_one` 是个循环：查完一个子问题，边上的 `after_search` 看一眼 `idx` 到没到 3，没到就回到自己，到了才进 `check`。图里没有 `for`，循环就是一条指回自己的边。`write` 和 `refuse` 两条分支最后都汇到 `END`。

三个环节都可能出错，而且**三个都不抛异常**：

| 环节 | 失败长什么样 | 后果 |
|---|---|---|
| `plan` | 子问题丢了主题里的专有名词，退化成「适用场景对比」这类泛词 | 搜出来的东西跟主题无关，但每条都有分数，看不出异常 |
| `search_one` | 检索返回 5 条不相关页面，`score` 照样 0.7 以上 | 资料是错的，格式却完全正常 |
| `check` | 判据过松，把无关资料当成证据放行 | 模型照着写，产出一份看不出问题的错报告 |

所以整条链路不靠 `try/except` 兜底——**没有异常可捕**。靠的是每一环自己的判断。

`check` 是这里的关键：没有它，模型看到 9 条不相关资料也会照写。代价是每轮多一次模型调用——把全部资料原样再发一遍（约 1000 输入 token），换回 2 个 token 的 `YES` 或 `NO`。

### 五个节点各自负责什么

| 节点 | 输入 | 输出 | 失败会怎样 |
|---|---|---|---|
| `plan` | `topic` | `sub_questions`（最多 3 条）、`idx=0` | 模型返回的不是 JSON 数组时兜底成 `[topic]`，只查一个子问题。不报错，只是覆盖面变窄 |
| `search_one` | `sub_questions[idx]` | `notes` 追加（每个子问题最多 3 条，按来源+正文前 40 字去重）、`idx+1` | 请求失败返回空列表，`idx` 照样 +1；正文短于 30 字的片段直接丢弃。**搜不到不等于出错** |
| `check` | `topic` + 全部 `notes` | `sufficient` | `notes` 为空时直接判 `False`，省掉一次模型调用；有笔记时把模型回复取大写作 `startswith("YES")` 判断 |
| `write` | 全部 `notes` | `report`（Markdown，正文带 `[n]`，文末列来源） | `notes` 为空时写一句「没有检索到相关资料」；模型编出越界编号时打警告并标注「（编号越界）」，不中断 |
| `refuse` | `topic` + `notes` 条数 | `report`（固定三行模板） | 不走模型，纯字符串拼接，不会失败 |

流转由三条边决定：`plan → search_one` 无条件；`search_one` 之后由 `after_search` 判断是回到自己还是进 `check`；`check` 之后由 `route_after_check` 二选一。

`plan` 退成单问题、`search_one` 返回空、`write` 写一句占位——这三处都把失败转成了正常返回值。不是偷懒，是这些失败没有异常可抛，只能在节点内部消化成可读的状态。

### 六个关键设计决策

| 设计 | 为什么 |
|---|---|
| 两种检索源统一成 `{q, source, text, score}` | 本地检索返回 `(document, 距离, metadata)`，联网返回带 `title` / `url` 的 JSON，字段完全不同。不统一的话，`check` 和 `write` 都得写两套分支。代价是 `source` 一列装两种东西：本地是「第 3 页」，联网是「标题 · URL」 |
| `write` 之前先跑 `check` | 模型看到不相关资料也会照写，产出一份看不出问题的错报告。加这道判断的代价是每轮多一次调用：资料要原样再发一遍（约 1000 输入 token），返回只有 2 个 token |
| 正文用 `[n]` 编号，不直接写 URL | 正文里塞 URL 会把一句话撕成碎片，同一来源出现十几次就会重复十几次。编号化之后，`add_references` 只列正文真正引用到的那几条 |
| `clip()` 按句截断，不按字截断 | 硬切 600 字会产生「……的加分项目包括」这种半句话，读起来像故障。改成回退到最近的 `。！？；`，最差只是短一点 |
| 拒答时 `sources` 返回空列表 | 否则界面自相矛盾：上面写「资料不足」，下面挂着 5 条来源，用户会以为模型只是懒得答。判断「该不该有来源」必须和「够不够」在同一个节点里做完 |
| prompt 之外再加一层代码校验 | `plan` 的 prompt 已经要求保留专有名词，但 `temperature=0` 也不保证稳定输出。`keep_topic` 检查主题里的英文词和年份有没有落进子问题，没有就把主题拼回前面 |

这六条都不是从「最佳实践」抄来的，是踩完之后补的。共同点是：**出事的时候都不报错**——字段不统一就静默拼错，检查缺失就静默编内容，编号越界只打一行日志。所以每一条都配了一个可观测的痕迹（打印、警告、拒答文案），让人能回头查。

### 怎么验证它没坏

一次成功说明不了什么。`labs/test_matrix.py` 用五个主题覆盖五种场景，逐个跑，出一张表：

| 主题 | 子问题 | 笔记 | 首条 score | check | 字数 | 耗时 |
|---|---|---|---|---|---|---|
| LangGraph 条件边怎么用 | 3 | 8 | 0.827 | YES | 2905 | 11.9s |
| 安庆师范大学综合测评加分规则 | 3 | 9 | 0.256 | **NO** | 80 | 6.9s |
| RAG 和微调的区别 | 3 | 9 | 0.897 | YES | 4093 | 14.4s |
| 2026 年国产大模型价格对比 | 3 | 9 | 0.833 | YES | 4962 | 17.4s |
| Python 数据可视化库怎么选 | 3 | 9 | 0.828 | YES | 3608 | 12.2s |

四行写出了报告，一行拒答。跑一整轮约 **70 秒**，成本是 14 次模型调用加 15 次检索。改完任何一处 prompt 或节点逻辑，重跑这张表就能看出有没有回退。

#### 那行 `NO` 值得单独说

安庆师范大学的综合测评细则不是公开文档，但检索并不是一无所获：第 2 个子问题命中了该校艺术与设计学院转载的《学生素质综合测评实施办法（试行）》，`score` 0.786。另外两路返回的是「几本」「录取分数线」这类招生页面。

九条里只有一条是真的，`check` 判了 `NO`，写 80 字拒答说明，没有拿那一条去撑一份 4000 字的报告。

这个判断偏保守，它可能误伤了一条本来能用的资料。但两份结果摆在面前——80 字说清「资料不足」，和 4000 字里一半结论来自招生页面——拒答是更好的默认值。这条限制记在后面的「已知边界」里。

#### `score` 不能当判据

同一批数据里能看到：第 10 周查「安庆师范大学综合测评」时，首条 `score` 是 **0.765**，来源却是**华北电力大学数理学院**。分数不低，学校不对。

`score` 衡量的是「这段文字和查询词有多像」，不衡量「内容对不对」。阈值只能挡住「完全不沾边」，挡不住「沾边但答错」——这就是检索之后还要有一道 `check` 读内容的原因。

---

## 历史版本

四个项目是研究助手的来路，现在都还能跑。

### 项目 4：本地知识库问答服务（第 5-7 周）

把项目 3 的单体脚本拆成 **FastAPI 服务层 + 业务模块 + 独立前端**，9 个接口，第一个能部署给别人调的版本。

```bash
python -m uvicorn api_rag:app --port 8000
```

`docker-compose.yml` 现在编排的是研究助手，不再起这个服务；要跑它只能用上面的本地命令。

### 项目 3：PDF 问答助手 V1（第 4 周）

上传 PDF → 切分入库 → 提问 → 只依据文档作答。**已归档**：界面和业务逻辑长在一个文件里，只有 Gradio 组件，没有服务层。

```bash
python -m labs.pdf_qa_app
# 然后浏览器打开 http://127.0.0.1:7860
```

### 项目 2：本地文档搜索 Demo（第 3 周）

输入问题返回最相关 3 段原文（带页码），**不接大模型**。用来验证语义检索到底有没有效——「英文模型处理中文静默失效」就是在这里发现的。

```bash
python build_knowledge_base.py              # 建库
python search_docs.py "综合测评怎么加分"      # 检索
```

### 项目 1：命令行 AI 学习助手（第 1-2 周）

4 种角色切换、流式输出、多轮记忆、三层异常保护。起点，既没有检索也没有服务。

```bash
python -m labs.assistant_v3
```

> 各周练习脚本都在 [`labs/`](labs/README.md)，用 `python -m labs.xxx` 运行。

研究助手没有重写检索：`research_graph.py` 直接 import 了项目 2/4 的 `kb_manager` 和 `search_docs`。本地检索那条路一直留着，只是当 `SOURCE = "web"` 时不会被调用。

---

## 已知边界

诚实写，不是待办清单：

- **`check` 只有 YES / NO 两档**：没有「部分够用」。9 条里 1 条真、8 条是招生页面时只能整体拒答，可能连那条真资料一起丢掉（第 10 周实测过安庆师大这个案例）
- **`score` 不能当可信度**：0.765 也可能来自别的学校。对不对题只有 `check` 读一遍才知道，而它只有一次机会
- **本地检索阈值 `MAX_DISTANCE = 0.8` 只对当前语料成立**：第 9 周从 1.1 收紧到 0.8（1.1 时实测 1.003 也被判命中）；换一份 PDF 要重新校准，否则要么误拒要么放过
- **服务完全公开，没有鉴权**：拿到 IP 就能消耗 DeepSeek token 和 Tavily 额度（免费 1000 次/月，一轮三个子问题用掉 3 次）
- **单进程，没有队列**：`uvicorn` 默认一个 worker，两人同时提交就排队，没有超时保护
- **报告只落盘，不入库**：`notes/*.md` 靠 bind mount 保住，但换机器查不到历史，也没法按主题检索
- **容器时区是 UTC**：`python:3.11-slim` 没装 `tzdata`，报告文件名里的时间戳比北京时间晚 8 小时
- **子问题固定 3 个**：`N_SUB = 3` 是硬上限，主题再复杂也只拆三路，宽主题会漏角度

---

## 文件说明

| 文件 | 说明 |
|---|---|
| `api_research.py` | **主服务入口**：`GET /research` 页面、`POST /research/stream` 流式接口，变量名是 `api` |
| `research_graph.py` | **研究图本体**：五个节点 + 条件边，`SOURCE` 在这里切本地 / 联网 |
| `static/research.html` | 研究助手前端，单文件原生 JS，逐行解析 SSE |
| `search_docs.py` | 本地检索，含 `MAX_DISTANCE = 0.8` 拒答阈值 |
| `kb_manager.py` | 知识库管理：上传入库 / 列清单 / 删除 |
| `chinese_embedding.py` | 中文 embedding（ONNX，不依赖 torch） |
| `build_knowledge_base.py` | 建库流水线：按页提取 → 切分 → 向量化 |
| `doc_loader.py` / `chunk_lab.py` | PDF 按页提取 / 切分参数实验 |
| `api_rag.py` | 项目 4 的服务入口（独立跑在 8000，不参与 compose） |
| `rag_qa.py` / `db.py` | 项目 4 的检索生成链路 / SQLite 对话历史 |
| `docs_helper.py` | 接口文档页替换 CDN，纯工具函数，不能直接运行 |
| `Dockerfile` / `docker-compose.yml` | 容器化与编排，端口 8011 |
| `.env.example` | 环境变量模板，复制成 `.env` 后填**两个** key |
| `docs/TESTING.md` | 项目 4 的边界测试记录（路径穿越、假 PDF、空文件等） |
| `labs/` | 第 1-7 周练习脚本 + 第 8-10 周实验，已在 `.dockerignore` 里排除，不进镜像 |
