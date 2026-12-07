import sys
import json
import asyncio
from urllib.parse import urlsplit

from app.utils.task_utils import add_done_task, add_running_task
from app.conf.bailian_mcp_config import mcp_config
from agents.mcp import MCPServerSse, MCPServerStreamableHttp
from app.core.logger import logger

async def mcp_call(query):
    """
    异步调用百炼MCP搜索服务的核心函数。
    
    该函数负责初始化MCP客户端，建立连接，调用远程工具，并返回原始结果。
    
    :param query: 要发送给百炼的搜索文本。上游通常传入改写后的问题。
    :return: 百炼返回的 CallToolResult，其中 content 是响应内容，isError 标记工具执行错误。
        缺少 API Key 或捕获到连接、调用异常时返回 None。
    """
    if not mcp_config.api_key:
        logger.warning("[MCP] 未配置 DASHSCOPE_API_KEY，跳过联网搜索")
        return None

    # 只检查 URL 路径末尾。百炼 /mcp 端点使用 Streamable HTTP，旧 /sse 端点用 SSE。
    endpoint_path = urlsplit(mcp_config.mcp_base_url or "").path.rstrip("/")
    server_class = MCPServerStreamableHttp if endpoint_path.endswith("/mcp") else MCPServerSse
    search_mcp = server_class(
        name="search_mcp",  # 本地客户端名称，便于识别日志中的连接。
        params={
            "url": mcp_config.mcp_base_url,  # 来自 MCP_DASHSCOPE_BASE_URL。
            # DASHSCOPE_API_KEY 填原始密钥，这里拼成百炼要求的 Bearer 鉴权头。
            "headers": {"Authorization": f"Bearer {mcp_config.api_key}"},
            "timeout": 300,  # HTTP 请求超时，单位为秒。
            "sse_read_timeout": 300  # 读取 SSE 事件流的等待超时，单位为秒。
        }
    )

    try:
        logger.info(f"[MCP] 正在连接百炼 WebSearch 服务: {mcp_config.mcp_base_url}")
        # 连接服务并初始化 MCP 会话，随后才能调用远程工具。
        await search_mcp.connect()
        
        logger.info(f"[MCP] 连接成功，正在调用工具 'bailian_web_search' 查询: {query}")
        # tool_name 对应百炼注册的搜索工具。query 是搜索文本，count 是请求返回的条数。
        # 这里请求 5 条。实际返回数量取决于百炼找到的结果。
        result = await search_mcp.call_tool(
            tool_name="bailian_web_search", 
            arguments={"query": query, "count": 5}
        )
        logger.info("[MCP] 工具调用完成，已获取返回结果")
        return result
        
    except Exception as e:
        logger.error(f"[MCP] 调用过程中发生异常: {e}", exc_info=True)
        return None
        
    finally:
        # 无论调用成功/失败，最终都关闭MCP连接（释放资源，异步方法）
        await search_mcp.cleanup()


def node_web_search_mcp(state):
    """
    LangGraph同步节点函数：处理MCP搜索逻辑，作为整个搜索流程的入口。
    
    该节点会调用 mcp_call 异步函数获取搜索结果，并将其解析为结构化数据存储到 state 中。
    
    :param state: LangGraph 工作流状态。搜索节点读取以下字段。
        session_id 用于在应用内跟踪当前会话的搜索进度，调用方须传入。
        rewritten_query 是优先使用的改写问题，缺少或为空时使用 original_query。
        is_stream 为 True 时向前端推送任务开始和完成进度。
    :return: 供后续节点合并的状态字段。web_search_docs 中每条结果包含 title、url 和 snippet。
        没有有效搜索结果时返回空字典。
    """
    logger.info("---node_web_search_mcp 开始处理---")
    
    # 1. 按会话 ID 记录任务进度，当前函数名用作节点标识。
    add_running_task(state["session_id"], sys._getframe().f_code.co_name, state.get("is_stream"))

    # 2. 获取查询词
    query = state.get("rewritten_query", "")
    if not query:
        # 尝试回退到原始查询
        query = state.get("original_query", "")
        
    docs = []
    
    # 3. 执行搜索
    if query:
        try:
            # LangGraph 调用的是同步节点，用 asyncio.run 等待异步 MCP 调用完成。
            logger.info(f"启动异步 MCP 调用，Query: {query}")
            
            # ======================================================================
            # MCP 返回结果格式解析说明
            # ----------------------------------------------------------------------
            # CallToolResult 定义在 mcp.types。工具响应由 content 中的内容块组成。
            # 此处按百炼 WebSearch 的格式读取第一个文本块，其中是包含 pages 的 JSON 字符串。
            #
            # 示例数据结构：
            # result.content[0].text = """
            # {
            #   "pages": [
            #     {
            #       "title": "HAK 180 烫金机使用手册",
            #       "url": "http://example.com/manual",
            #       "snippet": "在出厂默认状态下，若想设置局部转印..."
            #     },
            #     ...
            #   ]
            # }
            # """
            # ======================================================================
            result = asyncio.run(mcp_call(query))
            
            # 4. 解析结果
            if result and not result.isError and result.content:
                # 先取出工具的原始文本，再把 JSON 解码成字典。
                raw_text = result.content[0].text
                try:
                    data = json.loads(raw_text)
                    pages = data.get("pages") or []
                    
                    logger.info(f"MCP 返回原始页面数量: {len(pages)}")
                    
                    # 遍历结果，统一封装为结构化格式
                    for item in pages:
                        snippet = (item.get("snippet") or "").strip()
                        url = (item.get("url") or "").strip()
                        title = (item.get("title") or "").strip()
                        
                        # 搜索摘要会供后续重排节点使用，跳过没有摘要的网页。
                        if not snippet:
                            continue
                            
                        docs.append({"title": title, "url": url, "snippet": snippet})
                        
                except json.JSONDecodeError:
                    logger.error(f"MCP 返回结果解析 JSON 失败: {raw_text[:100]}...")
            else:
                if result and result.isError:
                    logger.error(f"MCP 返回错误: {result}")
                else:
                    logger.warning("MCP 返回结果为空或无效")

            logger.info(f"结构化搜索结果数量: {len(docs)}")
            
        except Exception as e:
            logger.error(f"MCP 搜索节点执行异常: {e}", exc_info=True)
    else:
        logger.warning("查询词为空，跳过 MCP 搜索")

    # 5. 标记任务结束
    add_done_task(state["session_id"], sys._getframe().f_code.co_name, state.get("is_stream"))
    
    logger.info("---node_web_search_mcp 处理结束---")
    
    # 若有有效搜索结果，返回结果供后续节点使用；无则返回空字典
    if docs:
        return {"web_search_docs": docs}
    return {}


if __name__ == '__main__':
    # 在项目根目录运行 python -m app.query_process.agent.nodes.node_web_search_mcp。
    # 自测会实际调用百炼。修改 rewritten_query 可以测试不同的搜索文本。
    print("\n" + "="*50)
    print(">>> 启动 node_web_search_mcp 本地测试")
    print("="*50)
    
    test_state = {
        "session_id": "test_mcp_session",  # 本地测试编号，用于记录节点开始和完成。
        "rewritten_query": "HAK 180 在出厂默认状态下，若想在纸张上只把烫金膜转印到顶部 50 mm–170 mm 的局部区域，应在操作面板上如何设置",
        "is_stream": False  # 自测只在终端输出结果。
    }

    try:
        # 调用MCP搜索节点函数，执行测试
        result_state = node_web_search_mcp(test_state)

        print("\n" + "="*50)
        print(">>> 测试结果摘要:")
        search_results = result_state.get('web_search_docs', [])
        print(f"搜索结果数量: {len(search_results)}")
        if search_results:
            print("首条结果预览:")
            print(json.dumps(search_results[0], indent=2, ensure_ascii=False))
        else:
            print("未获取到搜索结果")
        print("="*50)
        
    except Exception as e:
        logger.exception(f"测试运行期间发生未捕获异常: {e}")
