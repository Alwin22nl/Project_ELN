import unittest
from unittest.mock import Mock

from services.change_request_service import ChangeRequestService


class ChangeRequestFieldOrderTests(unittest.TestCase):
    def test_rheology_fields_are_returned_in_requested_order(self):
        repository = Mock()
        repository.get_test_fields.return_value = {
            "yield_stress": 1,
            "vis_at_10": 2,
            "vis_at_5": 3,
            "vis_at_1": 4,
            "humidity": 5,
        }
        service = ChangeRequestService(repository, None)

        fields = service.get_changeable_fields("rheology", 17)

        self.assertEqual(
            [field["field"] for field in fields],
            [
                "yield_stress",
                "vis_at_10",
                "vis_at_5",
                "vis_at_1",
                "humidity",
            ],
        )


if __name__ == "__main__":
    unittest.main()
