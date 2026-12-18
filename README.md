# 掌柜智库

面向产品手册的中文知识库。通过浏览器导入 PDF 或 Markdown，按商品型号检索资料并生成回答。前端由两个 FastAPI 服务直接提供，无需安装 Node.js 或访问外部 CDN。

## 快速启动

使用 Python 3.12 和 uv，在项目根目录执行以下命令。已有本地配置时保留原来的 `.env`。

```bash
uv sync --locked
test -f .env || cp .env.example .env
```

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

## 操作与验收

1. 在测试环境上传一份 UTF-8 Markdown，文件名与正文写明独立的测试型号，正文写入一条可核对的操作步骤。可点开导入记录查看节点和任务 ID。**同一商品名称再次导入会替换原有切片**，正式导入前请备份数据。
2. 显示已完成后，进入知识问答。点击操作指南模板，把选中的文字替换为该型号并发送，核对回答与原文。测试流式开关、连续追问、刷新恢复和新建对话。
3. 用获准上传的 PDF 重复验证，检查 MinerU 解析、图片和问答。若图片无法显示，检查浏览器能否访问配置的 MinIO 地址和图片对象。应用不会自动修改桶的匿名访问策略。MinIO 不可用时会尝试保留本地文件继续处理。
4. 运行回归测试。测试使用模拟的外部接口，无需真实 API 密钥。

```bash
uv run --locked python -m unittest discover -s test
```

## 部署范围

- 当前版本用于可信的本机环境。两个服务分别监听 127.0.0.1 的 8000 和 8001 端口。没有用户登录和租户隔离，请勿直接暴露到公网。移动端布局已适配，远程访问还需部署方提供受控的网络入口。
- 每个服务运行单个进程。任务进度与 SSE 队列存放在进程内，重启后失效。对话内容存入 MongoDB，最近 50 条可在页面恢复。对话入口和导入记录由当前浏览器保存。删除对话会删除对应历史，清理导入记录不会删除资料。
- 检索使用 BGE-M3、Milvus、HyDE、RRF 和本地 BGE 重排序。重排失败时回退到原始顺序。知识图谱节点尚未实现，未接入当前流程。
- 模型首次加载可能需要等待。若导入失败，使用任务 ID 在控制台或 `logs/` 中定位错误。检查 `output/` 的磁盘空间和权限。日志和文档可能含业务内容，交付时排除这些目录。
- 源码包包含页面、静态资源、提示词、锁文件、测试与配置模板。模型权重、数据库、原始文档、实际密钥和 Python 环境需另行准备。
