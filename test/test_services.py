"""无需联网或真实数据库的 API 回归测试。"""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.import_process.api import file_import_service as ingest
from app.query_process.api import query_service as chat
from app.utils.sse_utils import SSEEvent, get_sse_queue, push_to_session


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.chat = TestClient(chat.app)
        self.ingest = TestClient(ingest.app)

    def test_pages(self):
        for client, page in [(self.ingest, "import"), (self.chat, "chat")]:
            self.assertTrue(client.get("/health").json()["ok"])
            self.assertIn("掌柜智库", client.get(f"/{page}.html").text)
            for asset in ["ui.css", "hills.svg", "ui.js", f"{page}.js"]:
                self.assertEqual(client.get("/static/" + asset).status_code, 200)

    def test_invalid_files(self):
        for filename, content in [("../bad.pdf", b"bad"), ("file.txt", b"bad"), ("empty.md", b"")]:
            response = self.ingest.post("/upload", files={"files": (filename, content)})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.ingest.get("/status/not-found").status_code, 404)

    def test_blank_query(self):
        self.assertEqual(self.chat.post("/query", json={"query": "   "}).status_code, 422)

    @patch.object(chat.query_app, "invoke")
    def test_no_stale_answer(self, invoke):
        invoke.side_effect = [{"answer": "第一轮"}, {"answer": "第二轮"}, RuntimeError("private")]
        payload = {"query": "型号", "session_id": "repeat"}
        for answer in ("第一轮", "第二轮"):
            self.assertEqual(self.chat.post("/query", json=payload).json()["answer"], answer)
        response = self.chat.post("/query", json=payload)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private", response.text)

    @patch.object(chat.query_app, "invoke")
    def test_stream_closes(self, invoke):
        def respond(state):
            push_to_session(state["session_id"], SSEEvent.FINAL, {"answer": "完成"})
            return {"answer": "完成"}

        for event, action in [("final", respond), ("error", ValueError("private"))]:
            invoke.side_effect = action
            data = self.chat.post("/query", json={"query": "测试", "is_stream": True}).json()
            sid = data["session_id"]
            response = self.chat.get(f"/stream/{sid}")
            self.assertIn("event: " + event, response.text)
            self.assertNotIn("private", response.text)
            self.assertIsNone(get_sse_queue(sid))

    @patch.object(chat, "get_recent_messages")
    def test_history_images(self, recent):
        urls = ["https://example.invalid/a.jpg"]
        recent.return_value = [{"role": "assistant", "image_urls": urls}]
        self.assertEqual(self.chat.get("/history/demo").json()["items"][0]["image_urls"], urls)
