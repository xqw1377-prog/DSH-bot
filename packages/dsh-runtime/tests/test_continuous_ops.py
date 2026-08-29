"""持续值守：故障域隔离、源失败关闭、单轮异常不杀死循环。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dsh_runtime.continuous_ops import (
    DOMAIN_ASHARE,
    DOMAIN_CONTROL,
    DOMAIN_CRYPTO,
    LIVE_REFUSED,
    ContinuousOpsSupervisor,
    LiveModeRefused,
    OpsConfig,
    SourceHealth,
    StopLoop,
    WorkerSpec,
    ensure_shadow_env,
    probe_crypto_state,
    refuse_live,
    slim_ops,
)


class FakeProc:
    def __init__(self, name: str, pid: int):
        self.name = name
        self.pid = pid
        self.returncode: int | None = None
        self.terminated = False

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = -15


class FakeFactory:
    def __init__(self) -> None:
        self.pid = 1000
        self.history: list[str] = []
        self.by_name: dict[str, list[FakeProc]] = {}

    def __call__(self, spec: WorkerSpec) -> FakeProc:
        self.pid += 1
        proc = FakeProc(spec.name, self.pid)
        self.history.append(spec.name)
        self.by_name.setdefault(spec.name, []).append(proc)
        return proc

    def current(self, name: str) -> FakeProc:
        return self.by_name[name][-1]


def _cfg(tmp_path: Path) -> OpsConfig:
    data = tmp_path / "ops"
    snaps = tmp_path / "snaps"
    data.mkdir()
    snaps.mkdir()
    return OpsConfig(
        root=tmp_path,
        python="python",
        status_path=data / "status.json",
        pid_path=data / "supervisor.pid",
        stop_path=data / "stop",
        tick_seconds=1.0,
        stale_seconds=90.0,
        snapshot_dir=snaps,
        crypto_state=tmp_path / "state.json",
        ashare_wallet_url="http://127.0.0.1:8765/api/paper/wallet",
        restart_base=1.0,
    )


def _specs() -> dict[str, list[WorkerSpec]]:
    return {
        DOMAIN_CONTROL: [
            WorkerSpec("gateway", ["gw"]),
            WorkerSpec("risk-policy", ["rp"]),
            WorkerSpec("projection", ["pj"]),
        ],
        DOMAIN_CRYPTO: [
            WorkerSpec("crypto-export", ["ce"]),
            WorkerSpec("crypto-bot", ["cb"], requires_domain=DOMAIN_CONTROL, requires_source=True),
        ],
        DOMAIN_ASHARE: [
            WorkerSpec("ashare-export", ["ae"]),
            WorkerSpec("ashare-bot", ["ab"], requires_domain=DOMAIN_CONTROL),
        ],
    }


def _supervisor(tmp_path: Path, factory: FakeFactory, **probes) -> ContinuousOpsSupervisor:
    crypto_ok = probes.pop("crypto_ok", True)
    ashare_ok = probes.pop("ashare_ok", True)
    control_ok = probes.pop("control_ok", True)
    crypto_age = probes.pop("crypto_age", 3.0)

    def http(url: str) -> SourceHealth:
        if "8765" in url or "wallet" in url:
            return SourceHealth(ok=ashare_ok, detail="ashare-http")
        return SourceHealth(ok=control_ok, detail="healthz")

    def file(_path: Path, _now: float) -> SourceHealth:
        if crypto_ok:
            return SourceHealth(ok=True, age_seconds=crypto_age, detail="fresh")
        return SourceHealth(ok=False, age_seconds=crypto_age, detail="SOURCE_STALE")

    clock = {"t": 1000.0}

    return ContinuousOpsSupervisor(
        _cfg(tmp_path),
        specs=_specs(),
        spawn=factory,
        http_probe=http,
        file_probe=file,
        now=lambda: clock["t"],
        sleep=lambda _s: None,
        log=lambda _p: None,
    )


def test_refuse_live_fail_closed():
    with pytest.raises(LiveModeRefused, match="refuses live"):
        refuse_live({"DSH_CRYPTO_MODE": "live", "DSH_A_SHARE_MODE": "shadow"})
    with pytest.raises(LiveModeRefused, match="refuses live"):
        refuse_live({"DSH_CRYPTO_MODE": "shadow", "DSH_A_SHARE_MODE": "live"})
    refuse_live({"DSH_CRYPTO_MODE": "shadow", "DSH_A_SHARE_MODE": "shadow"})


def test_ensure_shadow_env_blocks_paper_and_writable_gateway():
    with pytest.raises(SystemExit, match="QUANT_GATEWAY_READ_ONLY"):
        ensure_shadow_env(
            {
                "DSH_CRYPTO_MODE": "shadow",
                "DSH_A_SHARE_MODE": "shadow",
                "QUANT_GATEWAY_READ_ONLY": "0",
                "DSH_LOCAL_PAPER": "0",
            }
        )
    with pytest.raises(SystemExit, match="DSH_LOCAL_PAPER"):
        ensure_shadow_env(
            {
                "DSH_CRYPTO_MODE": "shadow",
                "DSH_A_SHARE_MODE": "shadow",
                "QUANT_GATEWAY_READ_ONLY": "1",
                "DSH_LOCAL_PAPER": "1",
            }
        )


def test_crypto_worker_crash_does_not_stop_ashare(tmp_path):
    factory = FakeFactory()
    sup = _supervisor(tmp_path, factory)
    first = sup.tick()
    assert first["isolated"] is True
    assert first["coupled"] is False
    ashare_pid = factory.current("ashare-bot").pid
    crypto_pid = factory.current("crypto-bot").pid
    assert first["domains"][DOMAIN_ASHARE]["up"] is True
    assert first["domains"][DOMAIN_CRYPTO]["up"] is True

    factory.current("crypto-bot").returncode = 1
    second = sup.tick()
    assert factory.current("ashare-bot").pid == ashare_pid
    assert factory.current("ashare-bot").returncode is None
    assert factory.current("ashare-export").returncode is None
    assert second["domains"][DOMAIN_ASHARE]["up"] is True
    assert second["domains"][DOMAIN_CRYPTO]["restart_count"] >= 1
    assert factory.current("crypto-bot").pid != crypto_pid
    assert "ashare-bot" in factory.history
    assert factory.history.count("ashare-bot") == 1


def test_ashare_source_down_marks_unhealthy_crypto_keeps_running(tmp_path):
    factory = FakeFactory()
    sup = _supervisor(tmp_path, factory, ashare_ok=False)
    payload = sup.tick()
    crypto = payload["domains"][DOMAIN_CRYPTO]
    ashare = payload["domains"][DOMAIN_ASHARE]
    assert crypto["up"] is True
    assert crypto["source_ok"] is True
    assert factory.current("crypto-bot").returncode is None
    assert ashare["source_ok"] is False
    assert "ashare-http" in ashare["source_health"]
    assert factory.current("ashare-export").returncode is None


def test_stale_crypto_state_fails_closed_for_crypto_only(tmp_path):
    factory = FakeFactory()
    sup = _supervisor(tmp_path, factory, crypto_ok=False, crypto_age=180.0)
    payload = sup.tick()
    crypto = payload["domains"][DOMAIN_CRYPTO]
    ashare = payload["domains"][DOMAIN_ASHARE]
    assert crypto["source_ok"] is False
    assert crypto["source_health"] == "SOURCE_STALE"
    assert crypto["up"] is False
    assert "crypto-bot" not in factory.by_name
    assert "crypto-export" in factory.by_name
    assert ashare["up"] is True
    assert ashare["source_ok"] is True
    assert factory.current("ashare-bot").returncode is None


def test_probe_crypto_state_stale_and_missing(tmp_path):
    missing = tmp_path / "nope.json"
    assert probe_crypto_state(missing, 90, 1_000.0).detail == "CRYPTO_STATE_MISSING"

    state = tmp_path / "state.json"
    state.write_text(json.dumps({"last_update": 800.0, "balance": {}}), encoding="utf-8")
    stale = probe_crypto_state(state, 90, 1_000.0)
    assert stale.ok is False
    assert stale.detail == "SOURCE_STALE"
    assert stale.age_seconds == 200.0

    fresh = probe_crypto_state(state, 90, 820.0)
    assert fresh.ok is True


def test_supervisor_survives_single_cycle_exception(tmp_path):
    factory = FakeFactory()
    sup = _supervisor(tmp_path, factory)
    logged: list[dict] = []
    sup._log = logged.append
    sleeps = {"n": 0}

    def sleep(_seconds: float) -> None:
        sleeps["n"] += 1
        if sleeps["n"] >= 2:
            raise StopLoop()

    sup._sleep = sleep
    orig = sup.tick
    cycles = {"n": 0}

    def flaky() -> dict:
        cycles["n"] += 1
        if cycles["n"] == 1:
            raise RuntimeError("boom: transient tick failure")
        return orig()

    sup.tick = flaky  # type: ignore[method-assign]
    sup.run_forever()
    assert cycles["n"] == 2
    assert logged[0]["_loop"]["status"] == "error"
    assert "boom" in logged[0]["_loop"]["error"]
    assert logged[1]["_loop"]["status"] == "ok"
    assert logged[1]["domains"][DOMAIN_ASHARE]["up"] is True
    assert logged[1]["domains"][DOMAIN_CRYPTO]["up"] is True


def test_stop_one_domain_does_not_terminate_peer(tmp_path):
    factory = FakeFactory()
    sup = _supervisor(tmp_path, factory)
    sup.tick()
    ashare = factory.current("ashare-bot")
    sup.stop_domain(DOMAIN_CRYPTO)
    assert factory.current("crypto-bot").terminated is True
    assert ashare.terminated is False
    assert ashare.poll() is None


def test_slim_ops_and_status_file(tmp_path):
    factory = FakeFactory()
    sup = _supervisor(tmp_path, factory)
    payload = sup.tick()
    slim = slim_ops(payload)
    assert slim["isolated"] is True
    assert slim["coupled"] is False
    assert slim["mode"] == "SHADOW"
    assert slim["domains"][DOMAIN_CONTROL]["up"] is True
    written = json.loads(sup.config.status_path.read_text(encoding="utf-8"))
    assert written["isolated"] is True
    assert "LIVE" not in json.dumps(written)


def test_live_constant_mentions_modes():
    assert "DSH_CRYPTO_MODE" in LIVE_REFUSED
    assert "live" in LIVE_REFUSED
