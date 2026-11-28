from unittest.mock import patch

from app.auth import require_management_access
from app.main import app


def isolate_management_endpoint(test):
    """Exercise a domain endpoint independently of the console login contract."""
    test.enterContext(patch.dict(app.dependency_overrides, {require_management_access: lambda: None}))
