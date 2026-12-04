from concurrent.futures import ThreadPoolExecutor

from runtime.errors import BusinessError
from tests.helpers import RehearsalCase


class ReservationTests(RehearsalCase):
    def request(self, result, reference="HOLD-A", opening="WIN-SOUTH"):
        return {"result": result["result"], "reference": reference,
                "opening": opening, "group_name": "Rehearsal group"}

    def test_contract_change_invalidates_pending_hold_at_confirmation(self):
        hold = self.hold()
        self.assertEqual(hold["state"], "held")
        self.change_contract()
        with self.assertRaisesRegex(BusinessError, "Feature contract changed"):
            self.call("confirm", {"reference": "HOLD-A", "acknowledgement": "SIGN-A"}, "admin")
        self.assertEqual(self.call("unconfirmed")["holds"][0]["contract"], "FC-BASE")

    def test_interruption_invalidates_previously_bookable_result(self):
        result = self.search()
        self.call("interrupt-opening", {"opening": "WIN-SOUTH", "revision": 1,
                                        "blocked": True, "detail": "Power trip"})
        with self.assertRaisesRegex(BusinessError, "room revision changed"):
            self.call("hold", self.request(result))
        self.assertEqual(self.call("unconfirmed")["holds"], [])

    def test_unverified_degradation_cannot_be_claimed(self):
        result = self.search()
        with self.assertRaisesRegex(BusinessError, "not present"):
            self.call("hold", self.request(result, opening="WIN-OLD"))
        self.assertEqual(self.call("day-book", {"day": "2026-12-18"})["commitments"], [])

    def test_retired_reading_blocks_confirmation(self):
        self.hold()
        self.call("retire-reading", {"reading": "MIC-SOUTH"}, "admin")
        with self.assertRaisesRegex(BusinessError, "Acoustic evidence changed"):
            self.call("confirm", {"reference": "HOLD-A", "acknowledgement": "SIGN-A"}, "admin")
        stored = self.call("commitment", {"reference": "HOLD-A"})
        self.assertEqual([event["event"] for event in stored["changes"]], ["held"])

    def test_single_winner_when_holding_same_opening_concurrently(self):
        result = self.search()

        def attempt(ref):
            try:
                self.call("hold", self.request(result, reference=ref))
            except BusinessError as error:
                return str(error)
            return "held"

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(attempt, ("HOLD-A", "HOLD-B")))
        self.assertEqual(outcomes.count("held"), 1)
        self.assertEqual(len(self.call("unconfirmed")["holds"]), 1)
        self.assertTrue(any("already been claimed" in outcome for outcome in outcomes))

    def test_confirmation_witness_cannot_be_used_on_second_room(self):
        self.hold()
        self.hold("HOLD-B", "WIN-EAST")
        self.call("confirm", {"reference": "HOLD-A", "acknowledgement": "SIGN-A"}, "admin")
        with self.assertRaisesRegex(BusinessError, "already been used"):
            self.call("confirm", {"reference": "HOLD-B", "acknowledgement": "SIGN-A"}, "admin")
        self.assertEqual([entry["reference"] for entry in self.call("unconfirmed")["holds"]], ["HOLD-B"])

    def test_release_is_audited_under_the_actual_role(self):
        self.hold()
        self.call("confirm", {"reference": "HOLD-A", "acknowledgement": "SIGN-A"}, "admin")
        notice = {"reference": "HOLD-A", "notice": "Rehearsal postponed"}
        with self.assertRaisesRegex(BusinessError, "requires a supervisor"):
            self.call("release", notice)
        released = self.call("release", notice, "admin")
        self.assertEqual(released["state"], "released")
        stored = self.call("commitment", {"reference": "HOLD-A"}, "viewer")
        self.assertEqual([entry["role"] for entry in stored["changes"]], ["operator", "admin", "admin"])
        self.assertEqual(stored["changes"][-1]["witness"], notice["notice"])
        self.assertEqual(self.search()["choices"][0]["opening"], "WIN-SOUTH")

    def test_reopen_is_a_new_window_and_abandoned_hold_can_be_released(self):
        held = self.hold()
        self.assertEqual(held["opening"], "WIN-SOUTH")
        interrupt = {"opening": held["opening"], "revision": 1, "blocked": True,
                     "detail": "Temporary electrical inspection"}
        self.call("interrupt-opening", interrupt)
        with self.assertRaisesRegex(BusinessError, "room revision"):
            self.call("confirm", {"reference": held["reference"], "acknowledgement": "SIGN-LATE"}, "admin")
        self.call("release", {"reference": held["reference"], "notice": "Original hold overtaken"})
        reopened = self.call("interrupt-opening", dict(interrupt, revision=2, blocked=False))
        self.assertEqual(reopened["revision"], 3)
        replacement = self.hold("HOLD-REPLACEMENT")
        self.assertNotEqual(held["result"], replacement["result"])
        book = self.call("day-book", {"day": "2026-12-18", "district": "South"})
        self.assertEqual({entry["state"] for entry in book["commitments"]}, {"held", "released"})

    def test_operator_cannot_confirm_a_preliminary_hold(self):
        held = self.hold()
        sign = {"reference": held["reference"], "acknowledgement": "SIGN-ROLE"}
        with self.assertRaisesRegex(BusinessError, "Role cannot"):
            self.call("confirm", sign, "operator")
        current = self.call("commitment", {"reference": held["reference"]})
        self.assertEqual(current["commitment"]["state"], "held")
        signed = self.call("confirm", sign, "admin")
        self.assertEqual(signed["state"], "confirmed")
        self.assertEqual(signed["acknowledgement"], "SIGN-ROLE")

    def test_no_day_book_for_malformed_date(self):
        with self.assertRaises(BusinessError):
            self.call("day-book", {"day": "December 18"}, "viewer")
