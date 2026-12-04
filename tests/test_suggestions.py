from runtime import storage
from runtime.errors import BusinessError
from domain import commands
from tests.helpers import RehearsalCase


class SuggestionTests(RehearsalCase):
    def test_current_native_and_converted_choices_rank_deterministically(self):
        result = self.search()
        self.assertEqual([entry["opening"] for entry in result["choices"]], ["WIN-SOUTH", "WIN-EAST"])
        top, next_choice = result["choices"]
        self.assertGreater(top["score"], next_choice["score"])
        self.assertEqual((top["layout"], next_choice["layout"]), ("native", "converted"))
        self.assertEqual(result["degraded"][0]["opening"], "WIN-OLD")

    def test_minimum_overlap_is_applied_to_actual_interval(self):
        result = self.search(starts=1216, ends=1280, minimum_duration=45)
        self.assertEqual([entry["opening"] for entry in result["choices"]], ["WIN-EAST"])
        self.assertEqual(result["choices"][0]["ends"], 1280)
        self.assertEqual(len(result["degraded"]), 1)

    def test_degraded_candidates_are_queued_once_per_contract(self):
        for _ in range(2):
            self.search()
        queued = self.call("review-queue")["review_queue"]
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["epoch"], 1)
        with storage.transaction(self.db) as conn:
            commands.worker_once(conn)
        self.search()
        updated = self.call("review-queue")["review_queue"]
        self.assertEqual(updated[0]["processed"], 1)
        self.assertEqual(len(updated), 1)

    def test_size_never_survives_old_room_capacity(self):
        result = self.search(group_size=11)
        self.assertEqual([entry["room"] for entry in result["choices"]], ["ROOM-SOUTH"])
        self.assertEqual(result["degraded"][0]["room"], "ROOM-OLD")
        huge = self.search(group_size=15)
        self.assertEqual(huge["choices"], [])
        self.assertEqual(huge["degraded"], [])

    def test_latest_result_honors_claimed_window_even_on_replay(self):
        need = self.need()
        before = self.call("search", need, "viewer", key="intent-X")
        self.hold()
        after = self.call("search", need, "viewer", key="intent-X")
        self.assertNotEqual(before["result"], after["result"])
        self.assertEqual([entry["opening"] for entry in after["choices"]], ["WIN-EAST"])

    def test_receipt_persisted_with_truncation(self):
        result = self.search(limit=1)
        stored = self.call("search-receipt", {"result": result["result"]}, "viewer")
        self.assertFalse(stored["requires_refresh"])
        self.assertEqual(stored["result"]["day"], "2026-12-18")
        self.assertEqual(stored["recorded_choices"], [
            {"opening": "WIN-SOUTH", "reading": "MIC-SOUTH", "score": result["choices"][0]["score"]}
        ])
        self.change_contract()
        self.assertTrue(self.call("search-receipt", {"result": result["result"]})["requires_refresh"])

    def test_dirty_window_payload_is_rejected(self):
        for changes in ({"minimum_duration": 180}, {"day": "2026-02-29"}, {"group_size": True}):
            with self.subTest(changes=changes), self.assertRaises(BusinessError):
                self.search(**changes)
        stable = self.search()
        self.assertEqual(stable["result"], 1)
