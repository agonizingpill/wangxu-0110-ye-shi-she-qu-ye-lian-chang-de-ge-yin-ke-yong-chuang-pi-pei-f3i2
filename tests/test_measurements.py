from runtime.errors import BusinessError
from tests.helpers import RehearsalCase


class MeasurementTests(RehearsalCase):
    def reading(self, **fields):
        draft = {"code": "MIC-NEW", "room": "ROOM-SOUTH", "layout": "spectral",
                 "day": "2026-12-17", "inspector": "Night service",
                 "source_level": 79, "indoor_level": 76, "adjoining_level": 40}
        return self.call("record-reading", {**draft, **fields})

    def verify(self, measurement, **fields):
        record = {"reading": measurement["code"], "witness": "Office verifier",
                  "checksum": measurement["checksum"]}
        return self.call("verify-reading", {**record, **fields}, "admin")

    def test_coupled_channels_are_physical(self):
        with self.assertRaisesRegex(BusinessError, "cannot exceed"):
            self.reading(adjoining_level=77)
        with self.assertRaisesRegex(BusinessError, "cannot contain"):
            self.reading(layout="basic")
        good = self.reading()
        self.assertEqual(good["indoor_level"], 76)
        self.assertEqual(good["status"], "pending")

    def test_relabeling_a_reading_is_detected(self):
        original = self.reading()
        with self.assertRaisesRegex(BusinessError, "already been registered"):
            self.reading(code="MIC-COPY")
        new_data = self.reading(code="MIC-COPY", adjoining_level=41)
        self.assertNotEqual(original["checksum"], new_data["checksum"])
        self.assertEqual(new_data["status"], "pending")

    def test_independent_review_and_checksum(self):
        reading = self.reading()
        with self.assertRaisesRegex(BusinessError, "must differ"):
            self.verify(reading, witness="NIGHT SERVICE")
        with self.assertRaisesRegex(BusinessError, "checksum changed"):
            self.verify(reading, checksum="outdated")
        approved = self.verify(reading)
        self.assertEqual(approved["status"], "verified")

    def test_unverified_room_binding_fails(self):
        item = self.reading()
        binding = {"reading": item["code"], "contract": "FC-BASE", "room": item["room"]}
        with self.assertRaisesRegex(BusinessError, "verified reading"):
            self.call("bind-reading", binding)
        self.verify(item)
        self.assertEqual(self.call("bind-reading", binding)["epoch"], 1)
        self.assertEqual(self.search()["choices"][0]["reading"], "MIC-NEW")

    def test_retired_reading_is_saved_but_search_degrades(self):
        self.call("retire-reading", {"reading": "MIC-SOUTH"}, "admin")
        result = self.search()
        choice = next(item for item in result["degraded"] if item["opening"] == "WIN-SOUTH")
        self.assertEqual(choice["reason"], "reading retired")
        plain = self.call("readings", {"room": "ROOM-SOUTH"})
        self.assertEqual(plain["measurements"], [])
        historical = self.call("readings", {"room": "ROOM-SOUTH", "include_retired": True})
        self.assertEqual(historical["measurements"][0]["status"], "retired")

    def test_fresh_but_insufficient_isolation_is_filtered(self):
        item = self.verify(self.reading(indoor_level=62, adjoining_level=41))
        self.call("bind-reading", {"reading": item["code"], "room": item["room"], "contract": "FC-BASE"})
        result = self.search()
        self.assertNotIn("WIN-SOUTH", [entry["opening"] for entry in result["choices"]])
        self.assertNotIn("WIN-SOUTH", [entry["opening"] for entry in result["degraded"]])

    def test_future_reading_cannot_clear_a_past_session(self):
        item = self.verify(self.reading(day="2026-12-19"))
        self.call("bind-reading", {"reading": item["code"], "room": item["room"], "contract": "FC-BASE"})
        entry = next(item for item in self.search()["degraded"] if item["opening"] == "WIN-SOUTH")
        self.assertEqual(entry["reason"], "reading outside permitted effective dates")
        self.assertEqual(entry["state"], "review_required")

    def test_report_preserves_independent_witness_after_retirement(self):
        body = {"reading": "MIC-NEW"}
        original = self.reading()
        with self.assertRaisesRegex(BusinessError, "no independent verification"):
            self.call("verification-report", body)
        self.verify(original)
        current = self.call("verification-report", body, key="report")
        self.assertEqual(current["actual_loss"], 36)
        self.assertEqual(current["verified_by"], "Office verifier")
        self.assertEqual(current["checksum"], original["checksum"])
        self.call("retire-reading", body, "admin")
        retired = self.call("verification-report", body, key="report")
        self.assertEqual(retired["verified_by"], current["verified_by"])
        self.assertFalse(retired["usable"])
