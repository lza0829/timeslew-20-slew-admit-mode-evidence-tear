from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """每个用例一套全新的库，模块热重载，避免 seed 与连接串串味。"""
    db_file = tmp_path / "timeslew.db"
    monkeypatch.setenv("TIMESLEW_DB", str(db_file))

    for name in [m for m in list(sys.modules) if m == "app" or m.startswith("app.")]:
        del sys.modules[name]

    from fastapi.testclient import TestClient
    import app.main as main

    main = importlib.reload(main)
    with TestClient(main.app) as c:
        yield c
