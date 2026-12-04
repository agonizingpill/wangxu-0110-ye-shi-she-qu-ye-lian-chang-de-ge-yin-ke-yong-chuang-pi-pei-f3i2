"""Shared transactional fixtures for independently isolated test cases."""
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase

from domain import seed
from runtime import dispatch, storage


class RehearsalCase(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory(prefix="rehearsal-test-"))
        self.db = Path(directory) / "test.sqlite"
        with storage.transaction(self.db) as conn:
            seed.seed(conn)

    def call(self, name, body=None, role="operator", key=None):
        return dispatch.invoke(name, body if body is not None else {}, role, self.db, key)

    def need(self, **updates):
        defaults = {"day": "2026-12-18", "starts": 1140, "ends": 1280,
                    "group_size": 6, "minimum_duration": 45, "district": "South"}
        return {**defaults, **updates}

    def search(self, **updates):
        return self.call("search", self.need(**updates), "viewer")

    def change_contract(self, name="FC-NEW"):
        fields = {"name": name, "layout": "spectral", "max_age_days": 21,
                  "minimum_loss": 31, "permits_basic": False}
        self.call("new-contract", fields, "admin")
        return self.call("activate-contract", {"contract": name, "previous": "FC-BASE"}, "admin")

    def hold(self, reference="HOLD-A", opening="WIN-SOUTH"):
        ranked = self.search()
        return self.call("hold", {"reference": reference, "opening": opening,
                                  "result": ranked["result"], "group_name": "Piano practice"})
