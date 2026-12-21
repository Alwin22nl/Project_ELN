import unittest
from unittest.mock import patch

from repositories.curability_repository import CurabilityRepository


class CurabilityPrepOrderingTests(unittest.TestCase):
    def test_prep_list_prioritizes_24_hour_then_7_day_removal(self):
        class Cursor:
            query = None

            def execute(self, query):
                self.query = query

            def fetchall(self):
                return []

            def close(self):
                pass

        class Connection:
            def close(self):
                pass

        cursor = Cursor()
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=Connection()
        ), patch(
            "repositories.curability_repository.get_dict_cursor",
            return_value=cursor
        ):
            CurabilityRepository().get_prep_list()

        ordering = cursor.query.split("ORDER BY", 1)[1]
        self.assertIn("attempt_24h.discarded_at IS NULL", cursor.query)
        self.assertIn("attempt_7d.discarded_at IS NULL", cursor.query)
        self.assertIn(
            "WHEN attempt_24h.removed_at IS NULL THEN 0",
            ordering
        )
        self.assertIn(
            "WHEN attempt_7d.removed_at IS NULL THEN 1",
            ordering
        )
        self.assertIn(
            "COALESCE(attempt_24h.prepared_at, attempt_7d.prepared_at) ASC",
            ordering
        )


if __name__ == "__main__":
    unittest.main()
