"""用固定候选和模拟的 Milvus 响应验证检索策略，无需加载权重。"""
import unittest
from unittest.mock import Mock, patch

from app.import_process.agent.nodes import node_import_milvus as ingest
from app.query_process.agent.main_graph import route_after_item_confirm
from app.query_process.agent.nodes.node_item_name_confirm import (
    step_5_align_item_names, step_6_check_confirmation,
)
from app.query_process.agent.nodes.node_rerank import step_3_topk
from app.query_process.agent.nodes.node_rrf import reciprocal_rank_fusion


class RetrievalTests(unittest.TestCase):
    def resolve(self, *matches):
        result = step_5_align_item_names([{
            "extracted_name": "X1",
            "matches": [{"item_name": name, "score": score} for name, score in matches],
        }])
        return step_6_check_confirmation({}, result, "test", [], "X1 如何复位？")

    def test_exact_name_beats_higher_scoring_variant(self):
        state = self.resolve(("X1 Pro", .97), ("X1", .91))
        self.assertEqual(state["item_names"], ["X1"])
        self.assertEqual(route_after_item_confirm(state), "node_multi_search")

    def test_clarification_preserves_first_three_distinct_ranked_names(self):
        state = self.resolve(("D", .60), ("B", .72), ("A", .85),
                             ("A", .84), ("C", .65), ("A", .81))
        self.assertIn("A、B、C", state["answer"])
        self.assertNotIn("D", state["answer"])
        self.assertEqual(route_after_item_confirm(state), "node_answer_output")

    def test_lower_boundary_is_inclusive(self):
        self.assertIn("X1", self.resolve(("X1", .60))["answer"])

    def test_low_score_skips_retrieval(self):
        state = self.resolve(("X1", .59))
        self.assertIn("未找到", state["answer"])
        self.assertEqual(route_after_item_confirm(state), "node_answer_output")

    def test_rrf_accumulates_shared_chunk_across_sources(self):
        results = reciprocal_rank_fusion([
            ([{"id": 1}, {"id": 2}], 1.0),
            ([{"chunk_id": 2}, {"chunk_id": 3}], 1.0),
        ], max_results=2)
        self.assertEqual([doc["id"] for doc, _ in results], [2, 1])
        self.assertAlmostEqual(results[0][1], 1 / 62 + 1 / 61)

    def test_rerank_stops_at_score_gap(self):
        docs = [{"score": score} for score in (.95, .91, .20)]
        self.assertEqual(step_3_topk(docs), docs[:2])

    def test_incomplete_insert_skips_old_version_cleanup(self):
        client = Mock()
        client.insert.return_value = {"ids": [42], "insert_count": 2}
        chunks = [{"item_name": "X1"}, {"item_name": "X1"}]
        with (
            patch.object(ingest, "add_running_task"),
            patch.object(ingest, "step_1_check_input", return_value=(chunks, 1024)),
            patch.object(ingest, "step_2_prepare_collection", return_value=client),
            patch.object(ingest, "step_3_clean_old_data") as cleanup,
        ):
            with self.assertRaisesRegex(ValueError, "主键回填失败"):
                ingest.node_import_milvus({"task_id": "test"})
            cleanup.assert_not_called()
