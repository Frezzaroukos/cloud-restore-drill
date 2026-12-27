import os

import pytest


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """Keep the developer's own restic and AWS settings out of the tests."""
    for name in list(os.environ):
        if name.startswith(("RESTIC_", "AWS_")):
            monkeypatch.delenv(name)
