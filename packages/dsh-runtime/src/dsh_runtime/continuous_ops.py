"""双市场持续值守：独立故障域、探活、退避重启。只允许 Shadow。

控制面 / Crypto / A 股各自维护进程组与重启循环。
一个域崩溃或源不健康，不得停止另一个域。
不启动 6celue live14，不碰 zisu.db，不开放 live。
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from collections.abc import Callable, Mapping
from typing import Any, Protocol
from urllib.parse import urlparse

DOMAIN_CONTROL = "control-plane"
DOMAIN_CRYPTO = "crypto"
DOMAIN_ASHARE = "a-share"
DOMAINS = (DOMAIN_CONTROL, DOMAIN_CRYPTO, DOMAIN_ASHARE)

LIVE_REFUSED = (
    "continuous-ops refuses live: DSH_CRYPTO_MODE / DSH_A_SHARE_MODE "
    "must stay shadow or paper"
)


class StopLoop(Exception):
    """测试辅助：由注入的 sleep 抛出以结束循环。"""


class LiveModeRefused(SystemExit):
    """live 门禁：值守路径失败关闭。"""


@dataclass(frozen=True)
class SourceHealth:
    ok: bool
    age_seconds: float | None = None
    detail: str = ""


@dataclass(frozen=True)
class WorkerSpec:
    name: str
    argv: list[str]
    requires_domain: str | None = None
    requires_source: bool = False


class ProcessHandle(Protocol):
    pid: int | None

    def poll(self) -> int | None: ...

    def terminate(self) -> None: ...


Spawn = Callable[[WorkerSpec], ProcessHandle]
HttpProbe = Callable[[str], SourceHealth]
FileProbe = Callable[[Path, float], SourceHealth]
NowFn = Callable[[], float]
SleepFn = Callable[[float], None]
LogFn = Callable[[Mapping[str, Any]], None]


def refuse_live(env: Mapping[str, str] | None = None) -> None:
    env = os.environ if env is None else env
    if env.get("DSH_CRYPTO_MODE") == "live" or env.get("DSH_A_SHARE_MODE") == "live":
        raise LiveModeRefused(LIVE_REFUSED)


def ensure_shadow_env(env: Mapping[str, str] | None = None) -> None:
    """值守路径失败关闭：禁止 live / Paper 写路径 / 非只读 Gateway。"""
    env = os.environ if env is None else env
    refuse_live(env)
    if env.get("QUANT_GATEWAY_READ_ONLY") != "1":
        raise SystemExit("QUANT_GATEWAY_READ_ONLY must be 1 for continuous-ops")
    if env.get("DSH_LOCAL_PAPER") == "1":
        raise SystemExit("DSH_LOCAL_PAPER must be 0 for continuous-ops")


def load_dotenv(path: Path, *, override: bool = False) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if override or key not in os.environ:
            os.environ[key] = value


def resolve_repo_path(root: Path, raw: str | None) -> Path | None:
    if not raw:
        return None
    path = Path(raw)
    if path.is_absolute() or (len(raw) >= 2 and raw[1] == ":"):
        return path
    return root / path


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def parse_timestamp(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        return ts if ts > 0 else None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def probe_http(url: str, timeout: float = 2.0) -> SourceHealth:
    if not url:
        return SourceHealth(ok=False, detail="http_url_missing")
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            ok = 200 <= int(status) < 300
            return SourceHealth(ok=ok, detail=f"http={status}")
    except urllib.error.HTTPError as exc:
        return SourceHealth(ok=False, detail=f"http={exc.code}")
    except Exception as exc:  # noqa: BLE001 探活失败关闭
        return SourceHealth(ok=False, detail=f"http_error={type(exc).__name__}")


def probe_crypto_state(
    path: Path,
    stale_after_seconds: float,
    now: float,
) -> SourceHealth:
    """6celue state.json 新鲜度。过期只让 Crypto 失败关闭。"""
    if not path.is_file():
        return SourceHealth(ok=False, detail="CRYPTO_STATE_MISSING")
    age: float | None = None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return SourceHealth(ok=False, detail="CRYPTO_STATE_INVALID_JSON")
        observed = parse_timestamp(payload.get("last_update"))
        if observed is not None:
            age = max(0.0, now - observed)
    except (OSError, json.JSONDecodeError):
        return SourceHealth(ok=False, detail="CRYPTO_STATE_INVALID_JSON")
    if age is None:
        try:
            age = max(0.0, now - path.stat().st_mtime)
        except OSError:
            return SourceHealth(ok=False, detail="CRYPTO_STATE_STAT_FAILED")
    if age > stale_after_seconds:
        return SourceHealth(ok=False, age_seconds=age, detail="SOURCE_STALE")
    return SourceHealth(ok=True, age_seconds=age, detail="fresh")


def snapshot_age_seconds(path: Path, now: float) -> float | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    observed = parse_timestamp(
        payload.get("source_observed_at") or payload.get("exported_at")
    )
    if observed is None:
        return None
    return max(0.0, now - observed)


def default_pythonpath(root: Path) -> str:
    parts = [
        root / "packages" / "domain-contracts" / "src",
        root / "packages" / "dsh-runtime" / "src",
        root / "packages" / "dsh-snapshot-bridge" / "src",
        root / "services" / "quant-gateway" / "src",
        root / "services" / "projection-api" / "src",
        root / "services" / "risk-policy" / "src",
        root / "plugins" / "dsh-quant-gateway" / "src",
        root / "plugins" / "dsh-trade-approval" / "src",
        root / "plugins" / "dsh-crypto-agent" / "src",
        root / "plugins" / "dsh-a-stock-agent" / "src",
        root / "plugins" / "dsh-market-chief" / "src",
    ]
    sep = ";" if os.name == "nt" else ":"
    extra = os.environ.get("PYTHONPATH", "")
    return sep.join(str(p) for p in parts) + (f"{sep}{extra}" if extra else "")


def _port_from_url(url: str, fallback: int) -> int:
    parsed = urlparse(url)
    if parsed.port:
        return parsed.port
    return fallback


@dataclass
class OpsConfig:
    root: Path
    python: str
    status_path: Path
    pid_path: Path
    stop_path: Path
    tick_seconds: float = 5.0
    stale_seconds: float = 90.0
    export_every: float = 15.0
    bot_every: float = 60.0
    snapshot_dir: Path = Path(".data/shadow-snapshots")
    crypto_state: Path | None = None
    ashare_wallet_url: str = "http://127.0.0.1:8765/api/paper/wallet"
    gateway_url: str = "http://127.0.0.1:8001"
    risk_url: str = "http://127.0.0.1:8003"
    projection_url: str = "http://127.0.0.1:8004"
    http_timeout: float = 2.0
    restart_base: float = 2.0

    @classmethod
    def from_env(cls, root: Path, env: Mapping[str, str] | None = None) -> OpsConfig:
        env = os.environ if env is None else env
        data = resolve_repo_path(root, env.get("DSH_OPS_DIR") or ".data/continuous-ops")
        assert data is not None
        snapshot = resolve_repo_path(
            root, env.get("QUANT_GATEWAY_SNAPSHOT_DIR") or ".data/shadow-snapshots"
        )
        crypto_state = resolve_repo_path(root, env.get("DSH_CRYPTO_STATE_JSON"))
        python = env.get("DSH_OPS_PYTHON") or sys.executable
        return cls(
            root=root,
            python=python,
            status_path=resolve_repo_path(
                root, env.get("DSH_OPS_STATUS_FILE") or str(data / "status.json")
            )
            or (data / "status.json"),
            pid_path=data / "supervisor.pid",
            stop_path=data / "stop",
            tick_seconds=float(env.get("DSH_OPS_TICK_SECONDS", "5")),
            stale_seconds=float(env.get("DSH_SNAPSHOT_STALE_SECONDS", "90")),
            export_every=float(env.get("DSH_SNAPSHOT_EXPORT_EVERY_SEC", "15")),
            bot_every=float(env.get("DSH_CRYPTO_TICK_SECONDS", "60")),
            snapshot_dir=snapshot or (root / ".data" / "shadow-snapshots"),
            crypto_state=crypto_state,
            ashare_wallet_url=env.get(
                "DSH_A_SHARE_WALLET_URL", "http://127.0.0.1:8765/api/paper/wallet"
            ),
            gateway_url=env.get("QUANT_GATEWAY_URL", "http://127.0.0.1:8001"),
            risk_url=env.get("RISK_POLICY_URL", "http://127.0.0.1:8003"),
            projection_url=env.get("PROJECTION_API_URL", "http://127.0.0.1:8004"),
            http_timeout=float(env.get("DSH_SNAPSHOT_HTTP_TIMEOUT_SEC", "2")),
        )


def default_worker_specs(config: OpsConfig) -> dict[str, list[WorkerSpec]]:
    python = config.python
    scripts = config.root / "scripts"
    gw_port = _port_from_url(config.gateway_url, 8001)
    risk_port = _port_from_url(config.risk_url, 8003)
    proj_port = _port_from_url(config.projection_url, 8004)
    export = scripts / "run_snapshot_loop.py"
    return {
        DOMAIN_CONTROL: [
            WorkerSpec(
                "gateway",
                [
                    python,
                    "-m",
                    "uvicorn",
                    "quant_gateway.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(gw_port),
                ],
            ),
            WorkerSpec(
                "risk-policy",
                [
                    python,
                    "-m",
                    "uvicorn",
                    "risk_policy.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(risk_port),
                ],
            ),
            WorkerSpec(
                "projection",
                [
                    python,
                    "-m",
                    "uvicorn",
                    "projection_api.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(proj_port),
                ],
            ),
        ],
        DOMAIN_CRYPTO: [
            WorkerSpec(
                "crypto-export",
                [python, str(export), "--market", "CRYPTO", "--every", str(config.export_every)],
            ),
            WorkerSpec(
                "crypto-bot",
                [
                    python,
                    str(scripts / "run_crypto_bot.py"),
                    "--mode",
                    "shadow",
                    "--every",
                    str(config.bot_every),
                ],
                requires_domain=DOMAIN_CONTROL,
                requires_source=True,
            ),
        ],
        DOMAIN_ASHARE: [
            WorkerSpec(
                "ashare-export",
                [python, str(export), "--market", "A_SHARE", "--every", str(config.export_every)],
            ),
            WorkerSpec(
                "ashare-bot",
                [
                    python,
                    str(scripts / "run_a_stock_bot.py"),
                    "--mode",
                    "shadow",
                    "--every",
                    str(config.bot_every),
                ],
                requires_domain=DOMAIN_CONTROL,
            ),
        ],
    }


def spawn_process(spec: WorkerSpec, *, env: Mapping[str, str] | None = None) -> subprocess.Popen:
    """每个 worker 独立进程组，互不共用 trap。"""
    child_env = dict(os.environ if env is None else env)
    kwargs: dict[str, Any] = {
        "args": spec.argv,
        "env": child_env,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(**kwargs)


def terminate_handle(handle: ProcessHandle) -> None:
    pid = getattr(handle, "pid", None)
    if pid and os.name != "nt":
        try:
            os.killpg(pid, signal.SIGTERM)
            return
        except OSError:
            pass
    try:
        handle.terminate()
    except Exception:  # noqa: BLE001
        return


@dataclass
class DomainRuntime:
    name: str
    workers: dict[str, ProcessHandle] = field(default_factory=dict)
    restart_count: int = 0
    next_restart_at: dict[str, float] = field(default_factory=dict)
    source: SourceHealth = field(default_factory=lambda: SourceHealth(ok=False, detail="init"))
    last_error: str | None = None
    last_snapshot_age_seconds: float | None = None

    @property
    def up(self) -> bool:
        if not self.workers:
            return False
        return all(proc.poll() is None for proc in self.workers.values())


class ContinuousOpsSupervisor:
    """三域独立值守。tick 内单域异常不得传播。"""

    def __init__(
        self,
        config: OpsConfig,
        *,
        specs: dict[str, list[WorkerSpec]] | None = None,
        spawn: Spawn | None = None,
        http_probe: HttpProbe | None = None,
        file_probe: FileProbe | None = None,
        now: NowFn | None = None,
        sleep: SleepFn | None = None,
        log: LogFn | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.config = config
        self.specs = specs or default_worker_specs(config)
        self._spawn = spawn or (lambda spec: spawn_process(spec, env=self.env))
        self._http = http_probe or (
            lambda url: probe_http(url, timeout=config.http_timeout)
        )
        self._file = file_probe or (
            lambda path, ts: probe_crypto_state(path, config.stale_seconds, ts)
        )
        self._now = now or time.time
        self._sleep = sleep or time.sleep
        self._log = log or (lambda payload: print(json.dumps(payload, ensure_ascii=False), flush=True))
        self.env = dict(os.environ if env is None else env)
        self.domains = {name: DomainRuntime(name) for name in DOMAINS}
        self.supervisor_restarts = 0

    def domain_ready(self, name: str) -> bool:
        runtime = self.domains[name]
        return runtime.up and runtime.source.ok

    def _probe_source(self, name: str) -> SourceHealth:
        cfg = self.config
        if name == DOMAIN_CONTROL:
            checks = [
                self._http(cfg.gateway_url.rstrip("/") + "/healthz"),
                self._http(cfg.risk_url.rstrip("/") + "/healthz"),
                self._http(cfg.projection_url.rstrip("/") + "/healthz"),
            ]
            ok = all(item.ok for item in checks)
            detail = "; ".join(item.detail for item in checks)
            return SourceHealth(ok=ok, detail=detail)
        if name == DOMAIN_CRYPTO:
            if cfg.crypto_state is None:
                return SourceHealth(ok=False, detail="CRYPTO_STATE_MISSING")
            return self._file(cfg.crypto_state, self._now())
        return self._http(cfg.ashare_wallet_url)

    def _refresh_snapshot_age(self, name: str) -> float | None:
        market = {"crypto": "CRYPTO", "a-share": "A_SHARE"}.get(name)
        if not market:
            return None
        return snapshot_age_seconds(self.config.snapshot_dir / f"{market}.json", self._now())

    def _ensure_worker(self, runtime: DomainRuntime, spec: WorkerSpec) -> None:
        current = runtime.workers.get(spec.name)
        alive = current is not None and current.poll() is None
        if alive:
            return
        if spec.requires_domain and not self.domain_ready(spec.requires_domain):
            return
        if spec.requires_source and not runtime.source.ok:
            # 源不健康时 fail-closed：不拉起依赖新鲜源的 Bot
            return
        due = runtime.next_restart_at.get(spec.name, 0.0)
        now = self._now()
        if now < due:
            return
        was_running = spec.name in runtime.workers
        handle = self._spawn(spec)
        runtime.workers[spec.name] = handle
        if was_running:
            runtime.restart_count += 1
            failures = runtime.restart_count
            delay = min(
                self.config.restart_base * min(max(failures, 1), 10),
                self.config.restart_base * 10,
            )
            runtime.next_restart_at[spec.name] = now + delay
        else:
            runtime.next_restart_at[spec.name] = now

    def tick_domain(self, name: str) -> DomainRuntime:
        runtime = self.domains[name]
        runtime.source = self._probe_source(name)
        runtime.last_snapshot_age_seconds = self._refresh_snapshot_age(name)
        for spec in self.specs.get(name, []):
            self._ensure_worker(runtime, spec)
        return runtime

    def tick(self) -> dict[str, Any]:
        """一轮值守。单域异常只记入该域，不停止其它域。"""
        for name in DOMAINS:
            try:
                self.tick_domain(name)
            except Exception as exc:  # noqa: BLE001 故障域隔离
                self.domains[name].last_error = f"{type(exc).__name__}: {exc}"
        payload = self.status_payload()
        write_status(self.config.status_path, payload)
        return payload

    def status_payload(self) -> dict[str, Any]:
        domains: dict[str, Any] = {}
        for name, runtime in self.domains.items():
            workers = {}
            for wname, handle in runtime.workers.items():
                workers[wname] = {
                    "up": handle.poll() is None,
                    "pid": getattr(handle, "pid", None),
                }
            expected = [spec.name for spec in self.specs.get(name, [])]
            up = bool(expected) and all(
                wname in workers and workers[wname]["up"] for wname in expected
            )
            domains[name] = {
                "up": up,
                "source_ok": runtime.source.ok,
                "source_health": runtime.source.detail,
                "last_snapshot_age_seconds": runtime.last_snapshot_age_seconds,
                "restart_count": runtime.restart_count,
                "last_error": runtime.last_error,
                "workers": workers,
            }
        return {
            "as_of": _iso_now(),
            "mode": "SHADOW",
            "isolated": True,
            "coupled": False,
            "supervisor_pid": os.getpid(),
            "domains": domains,
        }

    def stop_domain(self, name: str) -> None:
        runtime = self.domains[name]
        for handle in list(runtime.workers.values()):
            terminate_handle(handle)
        runtime.workers.clear()

    def stop_all(self) -> None:
        """按域依次停止，不是一条共享 trap 杀光所有子进程。"""
        for name in DOMAINS:
            try:
                self.stop_domain(name)
            except Exception:  # noqa: BLE001
                continue

    def run_forever(self) -> None:
        """24h 无人值守：单轮异常绝不杀死循环。"""
        interval = max(self.config.tick_seconds, 1.0)
        failures = 0
        while True:
            if self.config.stop_path.is_file():
                self.stop_all()
                try:
                    self.config.stop_path.unlink()
                except OSError:
                    pass
                return
            started = self._now()
            try:
                payload = self.tick()
                failures = 0
                payload["_loop"] = {
                    "status": "ok",
                    "duration_seconds": round(self._now() - started, 1),
                    "consecutive_failures": 0,
                }
                self._log(payload)
                self._sleep(interval)
            except KeyboardInterrupt:
                self.stop_all()
                raise
            except StopLoop:
                return
            except Exception as exc:  # noqa: BLE001 循环守护
                failures += 1
                self.supervisor_restarts += 1
                wait = min(interval * min(failures, 10), interval * 10)
                self._log(
                    {
                        "_loop": {
                            "status": "error",
                            "error": f"{type(exc).__name__}: {exc}",
                            "duration_seconds": round(self._now() - started, 1),
                            "consecutive_failures": failures,
                            "next_interval_seconds": wait,
                        }
                    }
                )
                try:
                    self._sleep(wait)
                except StopLoop:
                    return


def write_status(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read_status(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {
            "supervisor": "down",
            "mode": "SHADOW",
            "isolated": True,
            "coupled": False,
            "domains": {},
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {
            "supervisor": "down",
            "mode": "SHADOW",
            "isolated": True,
            "coupled": False,
            "domains": {},
            "error": "STATUS_UNREADABLE",
        }
    if not isinstance(payload, dict):
        return {"supervisor": "down", "isolated": True, "coupled": False, "domains": {}}
    return payload


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def request_stop(config: OpsConfig) -> None:
    config.stop_path.parent.mkdir(parents=True, exist_ok=True)
    config.stop_path.write_text("stop\n", encoding="utf-8")
    if config.pid_path.is_file():
        try:
            pid = int(config.pid_path.read_text(encoding="utf-8").strip())
        except ValueError:
            return
        if pid_alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                return


def slim_ops(payload: Mapping[str, Any]) -> dict[str, Any]:
    domains = payload.get("domains") if isinstance(payload.get("domains"), dict) else {}
    slim = {}
    for name in DOMAINS:
        row = domains.get(name) if isinstance(domains.get(name), dict) else {}
        slim[name] = {
            "up": bool(row.get("up")),
            "source_ok": bool(row.get("source_ok")),
            "source_health": row.get("source_health"),
            "last_snapshot_age_seconds": row.get("last_snapshot_age_seconds"),
            "restart_count": int(row.get("restart_count") or 0),
        }
    return {
        "isolated": bool(payload.get("isolated", True)),
        "coupled": bool(payload.get("coupled", False)),
        "mode": payload.get("mode") or "SHADOW",
        "domains": slim,
    }
