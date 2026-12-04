"""Behavioral tests for the soundproofing-first ranking experiment.

Covers the task contract: identical eligibility across two fixed per-band draws,
bookable-only participation, retry receipt idempotency, stop/revert semantics,
receipt-based attribution for late confirmations, once-per-band reporting and
"confirmed then cancelled still counts as booked".
"""
from runtime import storage
from runtime.errors import BusinessError
from domain import experiment
from tests.helpers import RehearsalCase


class ExperimentTests(RehearsalCase):
    CODE = "EXP-TEST"

    def start_experiment(self, code=CODE, **body):
        payload = {"code": code}
        payload.update(body)
        return self.call("start-experiment", payload, "admin")

    def stop_experiment(self, code=CODE):
        return self.call("stop-experiment", {"code": code}, "admin")

    def report(self, code=CODE, role="viewer"):
        return self.call("experiment-report", {"code": code}, role)

    def band_search(self, band, **updates):
        return self.search(band=band, **updates)

    def arm_for(self, start_payload, band, code=CODE):
        return experiment.draw_arm(code, start_payload["experiment"]["salt"], band)

    def band_in_arm(self, start_payload, arm, names=()):
        candidates = list(names) + [f"BAND-CAND-{i:03d}" for i in range(80)]
        for name in candidates:
            if self.arm_for(start_payload, name) == arm:
                return name
        self.fail(f"No deterministic {arm} band among candidate names")

    def add_acoustic_flip_rooms(self, day="2026-12-19"):
        """Same-district weak isolation room vs other-district strong isolation room."""
        self.call("register-room", {"code": "ROOM-NEAR", "name": "Near South annex",
                                    "district": "South", "capacity": 12,
                                    "night_allowed": True}, "admin")
        self.call("register-room", {"code": "ROOM-FAR", "name": "Far North workshop",
                                    "district": "North", "capacity": 12,
                                    "night_allowed": True}, "admin")
        self.call("publish-opening", {"code": "WIN-NEAR", "room": "ROOM-NEAR", "day": day,
                                      "starts": 1140, "ends": 1260}, "operator")
        self.call("publish-opening", {"code": "WIN-FAR", "room": "ROOM-FAR", "day": day,
                                      "starts": 1140, "ends": 1260}, "operator")
        near = self.call("record-reading", {
            "code": "MIC-NEAR", "room": "ROOM-NEAR", "layout": "spectral", "day": "2026-12-15",
            "inspector": "Near desk", "source_level": 80, "indoor_level": 78,
            "adjoining_level": 48}, "operator")
        far = self.call("record-reading", {
            "code": "MIC-FAR", "room": "ROOM-FAR", "layout": "spectral", "day": "2026-12-15",
            "inspector": "Far desk", "source_level": 90, "indoor_level": 88,
            "adjoining_level": 30}, "operator")
        self.call("verify-reading", {"reading": "MIC-NEAR", "witness": "Independent verifier N",
                                     "checksum": near["checksum"]}, "admin")
        self.call("verify-reading", {"reading": "MIC-FAR", "witness": "Independent verifier F",
                                     "checksum": far["checksum"]}, "admin")
        self.call("bind-reading", {"contract": "FC-BASE", "room": "ROOM-NEAR",
                                   "reading": "MIC-NEAR"}, "operator")
        self.call("bind-reading", {"contract": "FC-BASE", "room": "ROOM-FAR",
                                   "reading": "MIC-FAR"}, "operator")

    def test_start_opens_two_arms_and_draws_are_fixed_per_band(self):
        started = self.start_experiment()
        self.assertEqual(started["status"], "running")
        self.assertEqual([(g["arm"], g["group"]) for g in started["groups"]],
                         [("control", "A"), ("treatment", "B")])
        control_band = self.band_in_arm(started, experiment.CONTROL)
        treatment_band = self.band_in_arm(started, experiment.TREATMENT)

        first_c = self.band_search(control_band)
        second_c = self.band_search(control_band)
        first_t = self.band_search(treatment_band)
        self.assertEqual(first_c["arm"], "control")
        self.assertEqual(first_c["group"], "A")
        self.assertEqual(first_t["arm"], "treatment")
        self.assertEqual(first_t["group"], "B")
        # Retrying the same trial search returns the original receipt.
        self.assertEqual(second_c["result"], first_c["result"])
        self.assertEqual(second_c["choices"], first_c["choices"])
        # Grouping never moves on later searches.
        self.assertEqual(self.band_search(control_band)["arm"], "control")
        self.assertEqual(self.band_search(treatment_band)["arm"], "treatment")

        status = self.call("experiment-status", {"code": self.CODE}, "viewer")
        assigned = {row["band"]: row["arm"] for row in status["assignments"]}
        self.assertEqual(assigned[control_band], "control")
        self.assertEqual(assigned[treatment_band], "treatment")

        report = self.report()
        stats = {g["arm"]: g for g in report["groups"]}
        self.assertEqual((stats["control"]["participating_bands"],
                          stats["treatment"]["participating_bands"]), (1, 1))
        self.assertEqual(report["totals"]["participating_bands"], 2)

    def test_plain_search_without_band_stays_on_original_ranking(self):
        self.start_experiment()
        result = self.search()
        self.assertEqual([entry["opening"] for entry in result["choices"]],
                         ["WIN-SOUTH", "WIN-EAST"])
        self.assertNotIn("experiment", result)
        self.assertNotIn("arm", result)
        report = self.report()
        self.assertEqual(report["totals"]["participating_bands"], 0)

    def test_search_without_bookable_recommendation_does_not_enroll(self):
        self.start_experiment()
        empty = self.band_search("BAND-EMPTY", group_size=15)
        self.assertEqual(empty["choices"], [])
        report = self.report()
        self.assertEqual(report["totals"]["participating_bands"], 0)
        self.assertEqual(report["bands"], [])
        # A later bookable search by another band enrolls exactly that band.
        self.band_search("BAND-LUCKY")
        report = self.report()
        self.assertEqual(report["totals"]["participating_bands"], 1)
        self.assertEqual([row["band"] for row in report["bands"]], ["BAND-LUCKY"])

    def test_retry_returns_original_receipt_and_counts_participation_once(self):
        started = self.start_experiment()
        band = self.band_in_arm(started, experiment.CONTROL)
        body = self.need(band=band)
        first = self.call("search", body, "viewer")
        retry = self.call("search", dict(body), "viewer")
        self.assertEqual(retry["result"], first["result"])
        self.assertEqual(retry, first)

        receipt = self.call("search-receipt", {"result": first["result"]}, "viewer")
        self.assertEqual([row["opening"] for row in receipt["recorded_choices"]],
                         [entry["opening"] for entry in first["choices"]])

        for _ in range(3):
            self.call("search", dict(body), "viewer")
        stats = {g["arm"]: g for g in self.report()["groups"]}
        self.assertEqual(stats["control"]["participating_bands"], 1)

    def test_body_retry_key_is_idempotent_and_rejects_changed_body(self):
        self.start_experiment()
        body = self.need(band="BAND-TOKEN", search_key="SEARCH-RETRY-1")
        first = self.call("search", body, "viewer")
        second = self.call("search", dict(body), "viewer")
        self.assertEqual(second["result"], first["result"])
        changed = self.need(band="BAND-TOKEN", search_key="SEARCH-RETRY-1", district="East")
        with self.assertRaisesRegex(BusinessError, "different body"):
            self.call("search", changed, "viewer")
        self.assertEqual(self.report()["totals"]["participating_bands"], 1)

    def test_both_groups_share_eligibility_but_ranking_differs(self):
        self.add_acoustic_flip_rooms()
        started = self.start_experiment()
        control_band = self.band_in_arm(started, experiment.CONTROL)
        treatment_band = self.band_in_arm(started, experiment.TREATMENT)

        control = self.band_search(control_band, day="2026-12-19")
        treatment = self.band_search(treatment_band, day="2026-12-19")
        # Same candidate set under both arms (identical inclusion conditions).
        self.assertEqual({e["opening"] for e in control["choices"]},
                         {"WIN-NEAR", "WIN-FAR"})
        self.assertEqual({e["opening"] for e in treatment["choices"]},
                         {"WIN-NEAR", "WIN-FAR"})
        # Original location-heavy ranking prefers the same-district room.
        self.assertEqual([e["opening"] for e in control["choices"]],
                         ["WIN-NEAR", "WIN-FAR"])
        # Soundproofing-first ranking promotes the better-isolated far room.
        self.assertEqual([e["opening"] for e in treatment["choices"]],
                         ["WIN-FAR", "WIN-NEAR"])
        self.assertGreater(treatment["choices"][0]["score"],
                           treatment["choices"][1]["score"])

    def test_stop_restores_original_order_and_old_receipt_still_books(self):
        self.add_acoustic_flip_rooms()
        started = self.start_experiment()
        treatment_band = self.band_in_arm(started, experiment.TREATMENT)
        trial = self.band_search(treatment_band, day="2026-12-19")
        self.assertEqual([e["opening"] for e in trial["choices"]], ["WIN-FAR", "WIN-NEAR"])

        self.stop_experiment()

        fresh = self.band_search(treatment_band, day="2026-12-19")
        self.assertEqual([e["opening"] for e in fresh["choices"]], ["WIN-NEAR", "WIN-FAR"])
        self.assertNotEqual(fresh["result"], trial["result"])
        self.assertNotIn("experiment", fresh)

        # The old trial receipt still passes the normal eligibility checks and books.
        held = self.call("hold", {"reference": "HOLD-OLD-RECEIPT", "result": trial["result"],
                                  "opening": "WIN-FAR", "group_name": treatment_band}, "operator")
        self.assertEqual(held["state"], "held")
        confirmed = self.call("confirm", {"reference": "HOLD-OLD-RECEIPT",
                                          "acknowledgement": "SIGN-OLD-RECEIPT"}, "admin")
        self.assertEqual(confirmed["state"], "confirmed")

        # A new band searching after the stop is not enrolled.
        self.band_search("BAND-AFTER-STOP", day="2026-12-19")

        report = self.report()
        stats = {g["arm"]: g for g in report["groups"]}
        self.assertEqual(stats["treatment"]["participating_bands"], 1)
        self.assertEqual(stats["treatment"]["booked_bands"], 1)
        self.assertEqual(stats["control"]["participating_bands"], 0)
        self.assertEqual(report["totals"]["participating_bands"], 1)
        self.assertEqual(report["totals"]["booked_bands"], 1)

    def test_late_confirmation_uses_the_reservation_receipt_into_original_trial(self):
        self.start_experiment()
        band = "BAND-LATE"
        search = self.band_search(band)
        arm = search["arm"]
        self.call("hold", {"reference": "HOLD-LATE", "result": search["result"],
                           "opening": "WIN-SOUTH", "group_name": "Late rehearsal band"}, "operator")
        self.stop_experiment()
        # Confirmation arrives after the trial stopped; attribution is via receipt.
        self.call("confirm", {"reference": "HOLD-LATE", "acknowledgement": "SIGN-LATE"}, "admin")
        # Cancelling after confirmation still counts as a successful booking.
        released = self.call("release", {"reference": "HOLD-LATE",
                                         "notice": "Cancelled after confirmation"}, "admin")
        self.assertEqual(released["state"], "released")

        stored = self.call("commitment", {"reference": "HOLD-LATE"}, "viewer")
        self.assertEqual([e["event"] for e in stored["changes"]],
                         ["held", "confirmed", "released"])

        report = self.report()
        stats = {g["arm"]: g for g in report["groups"]}
        self.assertEqual(stats[arm]["participating_bands"], 1)
        self.assertEqual(stats[arm]["booked_bands"], 1)
        row = next(b for b in report["bands"] if b["band"] == band)
        self.assertTrue(row["booked"])
        # The receipt itself keeps the original experiment snapshot.
        with storage.transaction(self.db) as conn:
            receipt = conn.execute("SELECT experiment,band,arm FROM availability_results WHERE id=?",
                                    (search["result"],)).fetchone()
        self.assertEqual((receipt["experiment"], receipt["band"], receipt["arm"]),
                         (self.CODE, band, arm))

    def test_report_counts_each_band_once_and_ever_confirmed_is_booked(self):
        self.start_experiment()
        bands = ["BAND-ONE", "BAND-TWO", "BAND-THREE", "BAND-FOUR"]
        searches = {band: self.band_search(band) for band in bands}
        arms = {band: result["arm"] for band, result in searches.items()}

        # Band ONE: books WIN-SOUTH, confirms, then cancels (release) -> still booked.
        self.call("hold", {"reference": "HOLD-ONE", "result": searches["BAND-ONE"]["result"],
                           "opening": "WIN-SOUTH", "group_name": "Band one"}, "operator")
        self.call("confirm", {"reference": "HOLD-ONE", "acknowledgement": "SIGN-ONE"}, "admin")
        self.call("release", {"reference": "HOLD-ONE", "notice": "Band one cancels"}, "admin")

        # Band TWO: books WIN-EAST and stays confirmed -> booked.
        self.call("hold", {"reference": "HOLD-TWO", "result": searches["BAND-TWO"]["result"],
                           "opening": "WIN-EAST", "group_name": "Band two"}, "operator")
        self.call("confirm", {"reference": "HOLD-TWO", "acknowledgement": "SIGN-TWO"}, "admin")

        # Band THREE: only searched -> participating, not booked.
        # Band FOUR: two separate confirmed reservations on the same opening
        # (the first was released), both via its own receipt -> counted once.
        r4 = searches["BAND-FOUR"]["result"]
        self.call("hold", {"reference": "HOLD-FOUR-1", "result": r4, "opening": "WIN-SOUTH",
                           "group_name": "Band four"}, "operator")
        self.call("confirm", {"reference": "HOLD-FOUR-1", "acknowledgement": "SIGN-FOUR-1"}, "admin")
        self.call("release", {"reference": "HOLD-FOUR-1", "notice": "First session moved"}, "admin")
        self.call("hold", {"reference": "HOLD-FOUR-2", "result": r4, "opening": "WIN-SOUTH",
                           "group_name": "Band four"}, "operator")
        self.call("confirm", {"reference": "HOLD-FOUR-2", "acknowledgement": "SIGN-FOUR-2"}, "admin")

        report = self.report()
        stats = {g["arm"]: g for g in report["groups"]}
        booked_bands = {"BAND-ONE", "BAND-TWO", "BAND-FOUR"}
        for arm in experiment.ARMS:
            arm_bands = [b for b in bands if arms[b] == arm]
            self.assertEqual(stats[arm]["participating_bands"], len(arm_bands))
            self.assertEqual(stats[arm]["booked_bands"],
                             len([b for b in booked_bands if arms[b] == arm]))
            # Alias structures agree with the canonical group rows.
            self.assertEqual(report["by_group"][arm]["participating_bands"],
                             stats[arm]["participating_bands"])
        self.assertEqual(report["totals"]["participating_bands"], 4)
        self.assertEqual(report["totals"]["booked_bands"], 3)
        # Four confirmation events exist (HOLD-ONE, HOLD-TWO, HOLD-FOUR-1/2), but
        # the two Band FOUR confirmations belong to one band counted once, and
        # Band ONE's cancellation after confirmation still counts as booked.
        self.assertEqual(sum(g["confirmed_commitments"] for g in report["groups"]), 4)
        detail = {row["band"]: row for row in report["bands"]}
        self.assertEqual(sorted(detail), sorted(bands))
        self.assertTrue(detail["BAND-ONE"]["booked"])
        self.assertTrue(detail["BAND-TWO"]["booked"])
        self.assertTrue(detail["BAND-FOUR"]["booked"])
        self.assertFalse(detail["BAND-THREE"]["booked"])
        # Direct storage check: booked metric is distinct bands, not commitments.
        with storage.transaction(self.db) as conn:
            distinct_booked = conn.execute(
                """
                SELECT COUNT(DISTINCT r.band) AS n
                FROM availability_results r
                JOIN commitments c ON c.result = r.id
                JOIN commitment_history h ON h.commitment = c.reference AND h.event='confirmed'
                WHERE r.experiment=?
                """, (self.CODE,),
            ).fetchone()["n"]
        self.assertEqual(distinct_booked, 3)

    def test_routed_experiment_command_and_aliases(self):
        routed = self.call("experiment", {"action": "start", "code": "EXP-ROUTED"}, "admin")
        self.assertEqual(routed["status"], "running")
        report = self.call("experiment-results", {"code": "EXP-ROUTED"}, "viewer")
        self.assertEqual(report["experiment"]["code"], "EXP-ROUTED")
        stopped = self.call("experiment-stop", {"code": "EXP-ROUTED"}, "admin")
        self.assertEqual(stopped["status"], "stopped")
        with self.assertRaises(BusinessError):
            self.call("stop-experiment", {"code": "EXP-ROUTED"}, "admin")
        with self.assertRaises(BusinessError):
            self.report(code="EXP-MISSING")

    def test_cannot_start_second_running_experiment(self):
        self.start_experiment()
        with self.assertRaisesRegex(BusinessError, "still running"):
            self.start_experiment(code="EXP-SECOND")
