# SpecWise 知型｜面向产品手册的 RAG 问答系统

**同一个问题，型号只差一个 Pro，操作步骤就完全不同。** 以仓库里的两份示例手册为例，用户问「怎么打印自检页？」时，需要先知道他手里是哪款打印机。

| 型号 | 手册给出的操作步骤 |
| --- | --- |
| [云笺 P10](examples/云笺-P10.md) | 待机时连续按两次进纸键 |
| [云笺 P10 Pro](examples/云笺-P10-Pro.md) | 进入「设置 → 设备信息 → 打印自检页」 |

SpecWise 用两条 LangGraph 工作流处理这个问题。导入时把商品名写入每个切片，问答时结合对话历史确认型号，再限定手册范围检索。型号不明确时，系统可以列出候选请用户确认。

[导入流程](#导入流程) · [问答流程](#问答流程) · [工程改进](#工程改进) · [快速启动](#快速启动) · [演示用例](#演示用例) · [回归测试](#回归测试)

| 文档导入 · 查看各节点进度 | 知识问答 · 流式回答与多轮追问 |
| --- | --- |
| [![文档导入首页](docs/images/import.png)](docs/images/import.png) | [![知识问答首页](docs/images/chat.png)](docs/images/chat.png) |

## 导入流程

[导入服务](app/import_process/api/file_import_service.py)为每个文件分配独立的 `task_id`。上传成功后，FastAPI 把[导入工作流](app/import_process/agent/main_graph.py)交给后台任务执行，页面轮询进度。只有状态变成 `completed`，才表示工作流执行完毕。

```mermaid
flowchart TD
    A["校验上传文件，保存本地副本并尝试归档至 MinIO"]
    A -->|PDF| B["MinerU 解析正文与图片"]
    A -->|Markdown| C["读取原文"]
    B --> D["处理图片与摘要，按章节切分正文"]
    C --> D
    D --> E["识别商品名，写回每个切片"]
    E --> F["将商品名向量写入 Milvus 商品名集合"]
    F --> G["拼接商品名和正文，BGE-M3 批量编码"]
    G --> H["写入 Milvus 切片集合"]
    H --> I{"核对数量"}
    I -->|写入数和主键数都匹配| J["保留新主键，清理同名旧切片"]
    I -->|数量异常| K["标记失败，跳过清理"]
```

### 手册如何变成可检索的数据

| 阶段 | 实现与取舍 |
| --- | --- |
| [PDF 解析](app/import_process/agent/nodes/node_pdf_to_md.py) | 将 PDF 统一转换为 Markdown。上传到 MinerU 遇到限流或部分服务端错误时最多尝试 4 次，上传失败后停止，不再轮询解析结果。 |
| [图文处理](app/import_process/agent/nodes/node_md_img.py) | 筛选正文引用的本地图片，用视觉模型生成摘要，上传图片至 MinIO 并回填链接与摘要。没有图片目录或无法初始化 MinIO 客户端时跳过该步骤。 |
| [章节切分](app/import_process/agent/nodes/node_document_split.py) | 按 Markdown 标题切分，忽略代码块中的伪标题。默认以 2,000 字符为长段拆分阈值，尝试把不足 500 字符的片段与父标题相同的后续片段合并。 |
| [商品识别](app/import_process/agent/nodes/node_item_name_recognition.py) | 用文件标题和前几个切片识别商品名，写回每个切片的 `item_name`。商品名本身也生成稠密和稀疏向量，存入独立集合。 |
| [切片向量化](app/import_process/agent/nodes/node_bge_embedding.py) | 每批处理 5 条，将「商品：云笺 P10 标签打印机，介绍：……」送入 BGE-M3，让脱离原文的操作步骤仍带有产品信息。 |

**为什么分两个集合？** 商品名集合负责回答「是哪款产品」，切片集合负责回答「该怎么操作」。两者通过 `item_name` 关联。当前按一份手册对应一个商品名设计，跨型号合集建议先拆开导入。

## 问答流程

[问答工作流](app/query_process/agent/main_graph.py)读取 MongoDB 中的对话历史，先做型号判断。确认型号后，常规检索、HyDE 检索和可选的联网搜索并行执行。只有两路本地结果参与 RRF 融合。

```mermaid
flowchart TD
    Q["当前问题与最近 10 条历史消息"] --> C["改写问题，检索商品名集合"]
    C -->|待确认| A["列出候选，请用户选择"]
    C -->|无匹配| U["请用户补充准确型号"]
    C -->|已确认| F["按商品名过滤切片集合"]
    F --> D["改写问题混合检索"]
    F --> H["HyDE 扩展后混合检索"]
    D --> R["RRF 按切片 ID 去重与融合"]
    H --> R
    C -->|已确认且启用联网| W["MCP 联网搜索"]
    W --> B["BGE 重排与动态截断"]
    R --> B
    B --> G["生成回答，保存会话"]
```

### 如何决定直接回答还是追问

[型号确认节点](app/query_process/agent/nodes/node_item_name_confirm.py)对每个提取出的商品名分别匹配。以单个型号为例，下面是[测试用例](test/test_retrieval.py)中的固定输入，分数用于验证路由规则。

| 候选情况 | 处理方式 | 示例 |
| --- | --- | --- |
| 有候选得分 > 0.85 | 高分候选中优先选同名项，否则取最高分 | 提取到 X1，X1 Pro 得 0.97、X1 得 0.91，选 X1 |
| 最高分在 0.60 至 0.85 之间，含两端 | 按排名去重，最多展示 3 个候选 | 最高分为 0.85，先请用户确认 |
| 没有候选或最高分 < 0.60 | 跳过正文检索，请用户补充型号 | X1 得 0.59，直接返回提示 |

这些阈值是经验参数。混合检索分数不代表正确概率，更换向量模型或商品库后需要重新验证。

### 两路检索如何合并

1. **召回。** [常规检索](app/query_process/agent/nodes/node_search_embedding.py)使用改写后的问题。[HyDE](app/query_process/agent/nodes/node_search_embedding_hyde.py)先生成一段假设性文档，再与问题拼接检索。假设文本只用于构造检索输入。两路均采用 Milvus 混合检索，稠密和稀疏向量权重分别为 0.8 和 0.2，每路最多返回 5 条。
2. **融合。** [RRF](app/query_process/agent/nodes/node_rrf.py)按排名计分。一个切片在两路中分别排第 2 和第 1，合计得分为 `1/62 + 1/61`，高于只在一路排第 1 的切片。这让两路都命中的内容有机会排到前面。
3. **重排。** [BGE 重排节点](app/query_process/agent/nodes/node_rerank.py)把本地结果与可选的联网摘要放在一起评分。相邻分数的绝对差达到 0.5 或相对差达到 25% 时提前截断，最多保留 10 条。重排失败时沿用输入顺序。

## 工程改进

SpecWise 基于尚硅谷课程实践项目扩展而来。后续迭代重做了导入与问答页面，补充了示例手册和回归测试，重点处理以下三个问题。

| 问题 | 改动 | 如何验证 |
| --- | --- | --- |
| 重复候选占据展示名额，无序去重还会打乱排名 | 先按分数排序，再按首次出现顺序去重 | [候选排序测试](test/test_retrieval.py)输入重复的 A 和多个低分项，检查前三项为 A、B、C |
| 更新手册时，写入失败可能导致原资料丢失 | [先写入并核对主键，再删除旧切片](app/import_process/agent/nodes/node_import_milvus.py)。同一进程内串行导入 | [异常测试](test/test_retrieval.py)模拟写入两条却只返回一个主键，确认没有调用清理函数 |
| 同一会话连续提问，失败后可能显示上一轮结果 | [查询服务](app/query_process/api/query_service.py)清理上一轮任务状态，异常时通知流式客户端并关闭事件流 | [接口测试](test/test_services.py)覆盖连续提问、失败响应和 SSE 结束事件 |

> **更新范围**　系统按识别出的商品名替换资料。若同一型号有多份互补文档，请先合并再导入。商品名和切片分步写入，清理失败时可能出现新旧版本并存。重要数据请先备份。

## 快速启动

使用 Python 3.12 和 uv，在项目根目录执行以下命令。页面由 FastAPI 直接提供，无需安装 Node.js。已有本地配置时保留原来的 `.env`。

```bash
uv sync --locked
test -f .env || cp .env.example .env
```

只想验证代码逻辑时，完成这一步即可运行[回归测试](#回归测试)。要体验完整问答，继续配置以下服务。

1. 准备 MongoDB、Milvus 和 MinIO。在 `.env` 中填写地址、认证信息和库名。注意 MongoDB 示例连接串没有认证信息。程序会在首次导入时创建所需 Milvus 集合。
2. 配置兼容 OpenAI 的模型服务及 `OPENAI_API_KEY`。导入 PDF 还需 `MINERU_API_TOKEN`。配置 `DASHSCOPE_API_KEY` 后会启用联网搜索。只上传可发送给这些服务的资料。
3. 检查两个模型目录。若未下载，在有网络的环境执行下列命令，已有可用权重时可跳过。CPU 环境将两个 FP16 开关设为 0。

```bash
uv run --locked python app/tool/download_bgem3.py
uv run --locked python app/tool/download_reranker.py
```

在两个终端分别运行以下命令。使用本机代理时，请让 127.0.0.1 和 localhost 绕过代理。

```bash
uv run --locked python -m app.import_process.api.file_import_service
```

```bash
uv run --locked python -m app.query_process.api.query_service
```

| 功能 | 页面 | 接口文档 |
| --- | --- | --- |
| 导入资料 | [文档导入](http://127.0.0.1:8000/import.html) | [导入 API](http://127.0.0.1:8000/docs) |
| 智能问答 | [知识问答](http://127.0.0.1:8001/chat.html) | [查询 API](http://127.0.0.1:8001/docs) |

请通过上述地址打开页面。两个服务的 `/health` 返回进程存活状态，数据库、模型和外部服务需要单独验收。

## 演示用例

完成上述配置后，在独立测试库中依次导入 [云笺 P10](examples/云笺-P10.md) 和 [云笺 P10 Pro](examples/云笺-P10-Pro.md)。两款产品均为虚构。将 `DASHSCOPE_API_KEY` 留空，避免引入网络资料。确认两个导入任务都完成后，按顺序提问。

| 操作 | 问题 | 根据手册应核对的内容 |
| --- | --- | --- |
| 新建会话 | 云笺 P10 标签打印机怎么打印自检页？ | 待机时连续按两次进纸键 |
| 同一会话追问 | 它能用 24 毫米的标签纸吗？ | 不能，最大宽度为 15 毫米 |
| 另开会话 | 云笺 P10 Pro 标签打印机怎么打印自检页？ | 设置 → 设备信息 → 打印自检页 |
| 同一会话追问 | 它支持哪些连接方式？ | 蓝牙和 2.4 GHz 无线局域网 |

表中列出的是验收标准。若出现型号混淆，先检查导入时识别的商品名，再对照查询日志中的候选分数、过滤条件和重排结果。

<details>
<summary>用 curl 验证上传、进度查询和多轮问答</summary>

在项目根目录上传一份示例手册。响应中的 `task_ids` 按文件顺序返回，复制第一个 ID 查询进度。

```bash
curl -sS -F 'files=@examples/云笺-P10.md' http://127.0.0.1:8000/upload
```

```bash
TASK_ID='替换为返回的任务ID'
curl -sS "http://127.0.0.1:8000/status/$TASK_ID"
```

查看 `running_list`、`done_list` 和 `error`。状态为 `completed` 后，用同一个会话 ID 先问具体型号，再用「它」追问。

```bash
SESSION_ID="demo-$(date +%s)"
for question in '云笺 P10 标签打印机怎么打印自检页？' '它能用 24 毫米的标签纸吗？'; do
  curl -sS http://127.0.0.1:8001/query \
    -H 'Content-Type: application/json' \
    -d "{\"query\":\"$question\",\"session_id\":\"$SESSION_ID\"}"
  echo
done
```

默认同步返回 `answer`、`image_urls` 和 `done_list`。若请求体包含 `"is_stream": true`，先读取响应里的 `session_id`，再通过 `GET /stream/{session_id}` 订阅 SSE 事件。

</details>

## 回归测试

安装依赖并复制配置模板后即可运行。当前共 17 项测试，使用固定候选和模拟服务响应，无需下载模型权重或填写真实密钥。

```bash
uv run --locked python -m unittest discover -s test
```

- [检索与入库](test/test_retrieval.py)覆盖同名优先、澄清与拒答、跨路去重、动态截断和主键回填异常。
- [服务接口](test/test_services.py)覆盖页面资源、上传校验、会话响应和流式事件。
- [PDF 解析](test/test_pdf_to_md.py)覆盖限流重试、解析失败和文件解压。

这些测试验证代码行为。检索命中率和回答正确率需要另用真实手册和标注问题测量。

## 部署范围

- 当前版本用于可信的本机环境。两个服务分别监听 127.0.0.1 的 8000 和 8001 端口。没有用户登录和租户隔离，请勿直接暴露到公网。移动端布局已适配，远程访问还需部署方提供受控的网络入口。
- 每个服务运行单个进程。任务进度与 SSE 队列存放在进程内，重启后失效。对话内容存入 MongoDB，最近 50 条可在页面恢复。对话入口和导入记录由当前浏览器保存。删除对话会删除对应历史，清理导入记录不会删除资料。
- 原文件上传 MinIO 失败时，导入服务会尝试继续处理本地副本。若回答中的图片无法显示，检查浏览器能否访问图片对象。应用不会自动修改桶的匿名访问策略。
- 模型首次加载可能需要等待。若导入失败，使用任务 ID 在控制台或 `logs/` 中定位错误。检查 `output/` 的磁盘空间和权限。日志和文档可能含业务内容，交付时排除这些目录。
- 源码包包含页面、静态资源、提示词、锁文件、测试与配置模板。模型权重、数据库、原始文档、实际密钥和 Python 环境需另行准备。
