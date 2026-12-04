from runtime import storage
from runtime.errors import BusinessError
from domain import seed
from tests.helpers import RehearsalCase


class ContractTests(RehearsalCase):
    def draft(self, name="FC-NEXT", **fields):
        body = {"name": name, "layout": "spectral", "max_age_days": 21,
                "minimum_loss": 31, "permits_basic": False}
        return self.call("new-contract", {**body, **fields}, "admin")

    def bind(self, room="ROOM-SOUTH", reading="MIC-SOUTH", name="FC-NEW"):
        return self.call("bind-reading", {"room": room, "reading": reading, "contract": name})

    def test_activation_confirms_previous_epoch(self):
        draft = self.draft()
        self.assertEqual(draft["status"], "draft")
        with self.assertRaisesRegex(BusinessError, "activation expectation"):
            self.call("activate-contract", {"contract": draft["name"], "previous": "FC-OLDER"}, "admin")
        active = self.call("active-contract", role="viewer")["contract"]
        self.assertEqual((active["name"], active["epoch"]), ("FC-BASE", 1))
        changed = self.call("activate-contract", {"contract": draft["name"], "previous": "FC-BASE"}, "admin")
        self.assertEqual((changed["status"], changed["epoch"]), ("active", 2))

    def test_retired_contract_cannot_reactivate(self):
        self.change_contract()
        with self.assertRaisesRegex(BusinessError, "Only a draft"):
            self.call("activate-contract", {"contract": "FC-BASE", "previous": "FC-NEW"}, "admin")
        self.assertEqual(self.call("active-contract")["contract"]["name"], "FC-NEW")

    def test_distinct_room_cannot_adopt_existing_reading(self):
        self.change_contract()
        with self.assertRaisesRegex(BusinessError, "physical room"):
            self.bind(room="ROOM-EAST")
        self.assertEqual(self.call("active-contract")["bindings"], [])

    def test_conversion_permission_is_explicit(self):
        east = next(choice for choice in self.search()["choices"] if choice["opening"] == "WIN-EAST")
        self.assertEqual(east["layout"], "converted")
        self.change_contract()
        with self.assertRaisesRegex(BusinessError, "cannot satisfy"):
            self.bind(room="ROOM-EAST", reading="MIC-EAST")
        self.assertEqual(self.call("active-contract")["bindings"], [])

    def test_activation_has_no_implicit_bindings(self):
        self.assertEqual(len(self.call("active-contract")["bindings"]), 3)
        self.change_contract()
        self.assertEqual(self.search()["choices"], [])
        self.assertEqual(self.call("active-contract")["bindings"], [])
        self.bind()
        self.assertEqual([entry["opening"] for entry in self.search()["choices"]], ["WIN-SOUTH"])

    def test_archived_binding_cannot_be_updated(self):
        self.change_contract()
        with self.assertRaisesRegex(BusinessError, "current contract"):
            self.bind(name="FC-BASE")
        with self.assertRaisesRegex(BusinessError, "no backwards conversion"):
            self.draft(layout="basic", permits_basic=True)

    def test_seed_preserves_live_contract(self):
        self.change_contract()
        self.bind()
        for _ in range(2):
            with storage.transaction(self.db) as conn:
                seed.seed(conn)
        active = self.call("active-contract")
        self.assertEqual(active["contract"]["name"], "FC-NEW")
        self.assertEqual(active["bindings"], [{"bound_epoch": 2, "reading": "MIC-SOUTH", "room": "ROOM-SOUTH"}])
