from runtime.errors import BusinessError
from tests.helpers import RehearsalCase


class RoomTests(RehearsalCase):
    def publish(self, **fields):
        body = {"code": "WIN-EXTRA", "room": "ROOM-SOUTH",
                "day": "2026-12-18", "starts": 1260, "ends": 1300}
        return self.call("publish-opening", {**body, **fields})

    def update(self, **fields):
        body = {"room": "ROOM-SOUTH", "revision": 1, "capacity": 4,
                "night_allowed": True, "enabled": True}
        return self.call("update-room", {**body, **fields}, "admin")

    def block(self, **fields):
        body = {"opening": "WIN-SOUTH", "revision": 1, "blocked": True,
                "detail": "Door frame inspection"}
        return self.call("interrupt-opening", {**body, **fields})

    def test_window_overlap(self):
        with self.assertRaisesRegex(BusinessError, "windows overlap"):
            self.publish(starts=1259)
        second = self.publish()
        self.assertEqual(second["starts"], 1260)
        self.assertEqual(second["revision"], 1)
        calendar = self.call("calendar", {"day": "2026-12-18"})
        self.assertIn("WIN-EXTRA", [row["code"] for row in calendar["openings"]])

    def test_even_partial_night_window_exceeds_policy(self):
        with self.assertRaisesRegex(BusinessError, "night rehearsal"):
            self.publish(room="ROOM-CLASS", starts=1100, ends=1150)
        earlier = self.publish(room="ROOM-CLASS", starts=1000, ends=1080)
        self.assertEqual(earlier["ends"], 1080)
        self.assertFalse(earlier["night_allowed"])

    def test_capacity_is_live(self):
        updated = self.update()
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["capacity"], 4)
        result = self.search(group_size=6)
        self.assertNotIn("WIN-SOUTH", [row["opening"] for row in result["choices"]])
        self.assertIn("WIN-SOUTH", [row["opening"] for row in self.search(group_size=4)["choices"]])

    def test_room_compare_and_swap(self):
        original = self.update()
        with self.assertRaisesRegex(BusinessError, "Room revision"):
            self.update(capacity=14)
        visible = {obj["code"]: obj for obj in self.call("calendar", {"day": "2026-12-18"})["openings"]}
        self.assertEqual(visible["WIN-SOUTH"]["capacity"], original["capacity"])
        self.assertEqual(visible["WIN-SOUTH"]["room_revision"], 2)

    def test_disabled_room_cannot_reopen(self):
        closed = self.block()
        self.assertEqual(closed["status"], "blocked")
        self.update(enabled=False)
        with self.assertRaisesRegex(BusinessError, "policy blocks"):
            self.block(revision=2, blocked=False)
        with self.assertRaisesRegex(BusinessError, "Disabled room cannot advertise"):
            self.publish()

    def test_confirmed_window_stays_open_until_supervisor_release(self):
        self.hold()
        self.call("confirm", {"reference": "HOLD-A", "acknowledgement": "SIGN-A"}, "admin")
        with self.assertRaisesRegex(BusinessError, "must be released"):
            self.block()
        self.call("release", {"reference": "HOLD-A", "notice": "Group requested cancellation"}, "admin")
        stopped = self.block()
        self.assertEqual(stopped["status"], "blocked")
        self.assertEqual(stopped["revision"], 2)

    def test_reopening_has_a_new_revision(self):
        self.block()
        with self.assertRaisesRegex(BusinessError, "Opening revision"):
            self.block(blocked=False)
        resumed = self.block(revision=2, blocked=False, detail="Door inspection passed")
        self.assertEqual(resumed["status"], "open")
        self.assertEqual(resumed["revision"], 3)
        self.assertEqual(self.search()["choices"][0]["opening"], "WIN-SOUTH")
