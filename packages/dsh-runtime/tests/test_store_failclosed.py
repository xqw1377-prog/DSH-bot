import pytest

from dsh_runtime.store import reset


def test_runtime_db_refuses_memory_in_production(monkeypatch):
    monkeypatch.setenv("DSH_ENV", "production")
    monkeypatch.delenv("DSH_RUNTIME_DB", raising=False)
    reset()
    with pytest.raises(RuntimeError, match="DSH_RUNTIME_DB"):
        from dsh_runtime.store import _connect

        _connect()
