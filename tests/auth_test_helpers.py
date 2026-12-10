from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def mock_active_user_access():
    def get_user_access(user_id):
        from flask import session

        return {
            "active": True,
            "user_role": session.get("role")
        }

    with patch(
        "helper.authentication_repository.get_user_access",
        side_effect=get_user_access
    ):
        yield
