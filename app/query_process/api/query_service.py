from pathlib import Path
import uuid
import uvicorn
from fastapi.staticfiles import StaticFiles
from app.utils.path_util import PROJECT_ROOT
from fastapi import FastAPI, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, ConfigDict
from starlette.middleware.cors import CORSMiddleware

from app.utils.task_utils import (clear_task, get_done_task_list, get_task_status,
    update_task_status, TASK_STATUS_PROCESSING, TASK_STATUS_COMPLETED, TASK_STATUS_FAILED)
from app.core.logger import logger
from app.utils.sse_utils import create_sse_queue, get_sse_queue, push_to_session, SSEEvent, sse_generator
from app.clients.mongo_history_utils import get_recent_messages, clear_history
from app.query_process.agent.main_graph import query_app

# 后续导入启动图对象
#from app.query_process.main_graph import query_app


# 定义fastapi对象
app = FastAPI(title="知型 · 知识问答", description="按产品型号检索手册，支持流式回答和会话历史查询。")
# 跨域问题解决
app.mount("/static", StaticFiles(directory=PROJECT_ROOT / "app/static"), name="static")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 返回chat.html页面
@app.get("/chat.html")  # 对外访问地址
async def chat():
    # 从 api -> query_process
    current_dir_parent_path = Path(__file__).absolute().parent.parent
    # 定义chat.html位置
    chat_html_path = current_dir_parent_path / "page" / "chat.html"
    # 如果不存在，抛出404异常
    if not chat_html_path.exists():
        raise HTTPException(status_code=404, detail=f"没有查询到页面，地址为：{chat_html_path}！")
    return FileResponse(chat_html_path)

# 定义接口接收的数据结构
class QueryRequest(BaseModel):
    """查询请求数据结构"""
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(..., min_length=1, description="查询内容")  # ...必须填写
    session_id: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,128}$", description="会话ID")
    is_stream: bool = Field(False, description="是否流式返回")



# 证明服务器启动即可
@app.get("/health")
async def health():
    """
    检查服务是否正常
    """
    return {"ok": True}


# 定义查询接口
def run_query_graph(session_id: str, user_query: str, is_stream: bool = True):
    try:
        result = query_app.invoke({"original_query": user_query, "session_id": session_id, "is_stream": is_stream})
        if not (result.get("answer") or "").strip():
            raise ValueError("未生成回答")
        update_task_status(session_id, TASK_STATUS_COMPLETED, is_stream)
        return result
    except Exception as exc:
        logger.exception("问答失败，session_id={}", session_id)
        update_task_status(session_id, TASK_STATUS_FAILED, is_stream)
        message = "问答失败，请检查模型和数据库连接后重试"
        if is_stream:
            push_to_session(session_id, SSEEvent.ERROR, {"error": message})
        else:
            raise HTTPException(502, message) from exc
    finally:
        if is_stream:
            push_to_session(session_id, SSEEvent.CLOSE, {})


@app.post("/query")
def query(background_tasks: BackgroundTasks, request: QueryRequest):
    """
    1 解析参数
    2 更新任务状态
    3 调用处理流程图
    4 返回结果
    :param background_tasks:
    :param request:
    :return:
    """
    user_query = request.query
    session_id = request.session_id if request.session_id else str(uuid.uuid4())

    is_stream = request.is_stream
    if get_task_status(session_id) == TASK_STATUS_PROCESSING:
        raise HTTPException(409, "当前会话正在处理上一条问题")
    clear_task(session_id)
    if is_stream:
        # 创建一个字典 存储对一个session_id : queue 结果队列
        create_sse_queue(session_id)
    # 更新任务状态
    # 当前会话id作为key! 整体装填处于运行中！
    update_task_status(session_id, TASK_STATUS_PROCESSING,is_stream)

    print("开始处理流程... 是否流式:", is_stream, f"其他参数:{user_query}, session_id:{session_id}")

    if is_stream:
        # 如果是流式，则返回一个流式响应，过程不断地推送
        # 运行执行图对象方法
        background_tasks.add_task(run_query_graph, session_id,user_query,is_stream)
        # 返回结果
        print("开始处理结果....")
        return {
            "message":"结果正在处理中...",
            "session_id":session_id
        }
    else:
        # 同步运行
        result = run_query_graph(session_id, user_query, is_stream)
        return {
            "message":"处理完成！",
            "session_id":session_id,
            "answer": result["answer"],
            "image_urls": result.get("image_urls", []),
            "done_list": get_done_task_list(session_id)
        }



@app.get("/stream/{session_id}")
async def stream(session_id: str, request: Request):
    if get_sse_queue(session_id) is None:
        raise HTTPException(404, "会话流不存在或已结束")
    """
    sse 实时返回结果
    """
    return StreamingResponse(
        sse_generator(session_id, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@app.get("/history/{session_id}")
def history(session_id: str, limit: int = 50):
    """
    查询当前会话历史记录
    """
    try:
        records = get_recent_messages(session_id, limit=limit)
        items = []
        for r in records:
            items.append({
                "_id": str(r.get("_id")) if r.get("_id") is not None else "",
                "session_id": r.get("session_id", ""),
                "role": r.get("role", ""),
                "text": r.get("text", ""),
                "rewritten_query": r.get("rewritten_query", ""),
                "item_names": r.get("item_names", []),
                "image_urls": r.get("image_urls") or [],
                "ts": r.get("ts")
            })
        return {"session_id": session_id, "items": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail="读取历史记录失败")


@app.delete("/history/{session_id}")
def clear_chat_history(session_id: str):
    count = clear_history(session_id)
    return {"message": "History cleared", "deleted_count": count}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8001)
