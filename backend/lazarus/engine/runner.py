"""Docker sandbox runner: executes cases inside hardened, network-less containers.

The FastAPI process never imports or executes the code under test. Every case
runs in a throw-away container with the controls required by the security
steering document (no network, non-root, dropped capabilities, resource limits,
read-only mounts, tmpfs-only writes, no Docker socket).
"""
from __future__ import annotations

import json
import logging
import os
import atexit
import secrets
import shutil
import threading
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from lazarus.engine.types import Case, CaseResult, StepResult

logger = logging.getLogger(__name__)

# Pinned by digest so the baseline runtime cannot drift silently.
LEGACY_IMAGE = "python@sha256:6c1ffdff499e29ea663e6e67c9b6b9a3b401d554d2c9f061f9a45344e3992363"  # 2.7.18
MODERN_IMAGE = "python@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34"  # 3.11
# Built locally from engine/images/modern-runtime (`make engine-images`).
MODERN_APP_IMAGE = "lazarus-modern-runtime:2"
POSTGRES_IMAGE = "postgres@sha256:3d0f7584ed7d04e27fa050d6683a74746608faf21f202be78460d679cc56461f"  # 15.18-alpine
RUNTIMES = ("sqlite-module", "postgres-app")
LABEL = {"lazarus.engine": "1"}

HARNESS_DIR = Path(__file__).resolve().parent / "harness_mount"
CHUNK_SIZE = 50
CHUNK_TIMEOUT_S = 60
MAX_STDOUT_BYTES = 8 * 1024 * 1024
MAX_STDERR_BYTES = 4 * 1024


class SandboxError(Exception):
    """Infrastructure failure (Docker unavailable, image missing)."""


ALLOW_NO_NNP_ENV = "LAZARUS_SANDBOX_ALLOW_NO_NNP"
# Snap-packaged Docker has a private /tmp, so bind sources must live elsewhere.
SCRATCH_ENV = "LAZARUS_SANDBOX_SCRATCH"


def scratch_root() -> Path:
    root = Path(os.environ.get(SCRATCH_ENV) or Path.home() / ".cache" / "lazarus" / "sandbox")
    root.mkdir(parents=True, exist_ok=True)
    return root


def container_config(image: str, mounts: list[str], no_new_privileges: bool = True,
                     harness: str = "harness.py", network: str = "none",
                     extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    """Return the hardened container settings. Exposed so tests can assert them.

    network is "none" except for the postgres-app runtime, which joins a
    per-run internal network (no route outside it) holding only PostgreSQL."""
    return {
        "image": image,
        "command": ["python", "/harness/%s" % harness],
        "network_mode": network,
        "labels": dict(LABEL),
        "user": "1001:1001",
        "mem_limit": "256m",
        "memswap_limit": "256m",
        "nano_cpus": 500_000_000,
        "pids_limit": 64,
        "read_only": True,
        "tmpfs": {"/tmp": "rw,size=32m,mode=1777,nosuid,nodev,noexec"},
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"] if no_new_privileges else [],
        "volumes": mounts,
        "working_dir": "/tmp",
        "environment": {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0", "HOME": "/tmp",
                        **(extra_env or {})},
        "detach": True,
    }


class DockerSandboxRunner:
    def __init__(self, fixture_db_dir: str, workers: int = 2, modern_runtime: str = "sqlite-module",
                 legacy_image: str = LEGACY_IMAGE, modern_image: str | None = None) -> None:
        if modern_runtime not in RUNTIMES:
            raise ValueError("modern_runtime must be one of %s" % (RUNTIMES,))
        self.fixture_db_dir = str(Path(fixture_db_dir).resolve())
        self.workers = workers
        self.modern_runtime = modern_runtime
        default_modern = MODERN_APP_IMAGE if modern_runtime == "postgres-app" else MODERN_IMAGE
        self.images = {"legacy": legacy_image, "modern": modern_image or default_modern}
        self._client: Any = None
        self._pg: dict[str, Any] | None = None
        self._pg_lock = threading.Lock()
        self.no_new_privileges = True
        self.environment: dict[str, str] = {}

    # -- public -----------------------------------------------------------
    def run(self, side: str, source_dir: str, cases: list[Case]) -> dict[str, CaseResult]:
        if side not in self.images:
            raise ValueError("side must be 'legacy' or 'modern'")
        source = str(Path(source_dir).resolve())
        chunks = [cases[i:i + CHUNK_SIZE] for i in range(0, len(cases), CHUNK_SIZE)]
        results: dict[str, CaseResult] = {}
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for partial in pool.map(lambda c: self._run_chunk(side, source, c), chunks):
                results.update(partial)
        return results

    def close(self) -> None:
        """Remove the PostgreSQL server and its network (postgres-app runtime)."""
        with self._pg_lock:
            pg, self._pg = self._pg, None
        if not pg:
            return
        for action in (lambda: pg["container"].remove(force=True), lambda: pg["network"].remove()):
            try:
                action()
            except Exception:
                logger.warning("sandbox cleanup failed")

    def __enter__(self) -> "DockerSandboxRunner":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def run_appcheck(self, source_dir: str, timeout_s: int = 200) -> list[dict[str, Any]]:
        """Compile, import, migrate and test a synthesized application in the sandbox.

        Returns [{"name", "ok", "detail"}]. Infrastructure failures raise SandboxError; an
        application that cannot start is a failed check, never a crash."""
        if self.modern_runtime != "postgres-app":
            raise ValueError("app checks need the postgres-app runtime")
        client = self._docker()
        pg = self._postgres()
        workdir = Path(tempfile.mkdtemp(prefix="appcheck-", dir=scratch_root()))
        workdir.chmod(0o755)
        container = None
        try:
            staged = workdir / "source"
            shutil.copytree(source_dir, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".kiro"))
            staged_harness = workdir / "harness"
            shutil.copytree(HARNESS_DIR, staged_harness, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for root in (staged, staged_harness):
                for path in [root, *root.rglob("*")]:
                    path.chmod(0o755 if path.is_dir() else 0o644)
            mounts = ["%s:/source:ro" % staged, "%s:/harness:ro" % staged_harness]
            config = container_config(self.images["modern"], mounts, self.no_new_privileges,
                                      "appcheck_harness.py", pg["network"].name, {"VERIFY_PG_SERVER": pg["url"]})
            try:
                container = client.containers.run(**config)
            except Exception as exc:
                raise SandboxError("could not start app-check container: %s" % exc) from exc
            try:
                container.wait(timeout=timeout_s)
            except Exception:
                try:
                    container.kill()
                except Exception:
                    pass
                return [{"name": "app check completed", "ok": False,
                         "detail": "timed out after %d s and was killed" % timeout_s}]
            out = container.logs(stdout=True, stderr=False).decode("utf-8", "replace")
            err = container.logs(stdout=False, stderr=True)[-MAX_STDERR_BYTES:].decode("utf-8", "replace")
            for line in reversed(out.splitlines()):
                try:
                    return json.loads(line)["checks"]
                except (ValueError, KeyError):
                    continue
            return [{"name": "app check completed", "ok": False,
                     "detail": "the checker produced no result: %s" % (err.strip()[-400:] or "no output")}]
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception:
                    logger.warning("could not remove app-check container")
            shutil.rmtree(workdir, ignore_errors=True)

    # -- internals --------------------------------------------------------
    def _postgres(self) -> dict[str, Any]:
        """Start (once) a hardened PostgreSQL on a fresh internal network."""
        with self._pg_lock:
            if self._pg:
                return self._pg
            client = self._docker()
            name = "lazarus-pg-%s" % secrets.token_hex(4)
            password = secrets.token_hex(16)   # per-run, never a host secret
            network = client.networks.create(name + "-net", driver="bridge", internal=True, labels=dict(LABEL))
            try:
                container = client.containers.run(
                    POSTGRES_IMAGE, name=name, detach=True, network=network.name, labels=dict(LABEL),
                    user="70:70", cap_drop=["ALL"], read_only=True, mem_limit="512m", pids_limit=128,
                    security_opt=["no-new-privileges:true"] if self.no_new_privileges else [],
                    tmpfs={"/var/lib/postgresql/data": "rw,size=512m,uid=70,gid=70,mode=0700",
                           "/var/run/postgresql": "rw,size=8m,uid=70,gid=70", "/tmp": "rw,size=16m"},
                    environment={"POSTGRES_USER": "verify", "POSTGRES_PASSWORD": password,
                                 "POSTGRES_DB": "postgres", "POSTGRES_HOST_AUTH_METHOD": "scram-sha-256"},
                    command=["postgres", "-c", "fsync=off", "-c", "synchronous_commit=off",
                             "-c", "full_page_writes=off", "-c", "max_connections=60"])
            except Exception as exc:
                network.remove()
                raise SandboxError("could not start PostgreSQL: %s" % exc) from exc
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                code, _ = container.exec_run(["pg_isready", "-U", "verify", "-h", "127.0.0.1"])
                if code == 0:
                    break
                time.sleep(0.3)
            else:
                container.remove(force=True)
                network.remove()
                raise SandboxError("PostgreSQL did not become ready within 30 s")
            atexit.register(self.close)
            self._pg = {"container": container, "network": network,
                        "url": "postgresql://verify:%s@%s:5432" % (password, name)}
            self.environment["modern_database"] = "PostgreSQL 15.18 (%s), internal network, tmpfs, fsync off" % POSTGRES_IMAGE[:28]
            return self._pg

    def _docker(self) -> Any:
        if self._client is None:
            try:
                import docker
                client = docker.from_env()
                client.ping()
            except Exception as exc:
                raise SandboxError("Docker is not available: %s" % exc) from exc
            self._probe_no_new_privileges(client)
            if self.modern_runtime == "postgres-app":
                try:
                    image = client.images.get(self.images["modern"])
                except Exception as exc:
                    raise SandboxError("modern runtime image %s is missing; run `make engine-images`"
                                       % self.images["modern"]) from exc
                self.environment["modern_runtime_image"] = "%s (%s)" % (self.images["modern"], image.id[:19])
            self._client = client
        return self._client

    def _probe_no_new_privileges(self, client: Any) -> None:
        """Some hosts (e.g. snap-packaged Docker under AppArmor) cannot exec any
        binary when no-new-privileges is set. Never drop the control silently."""
        try:
            client.containers.run(self.images["modern"], ["python", "-c", "pass"],
                                  network_mode="none", security_opt=["no-new-privileges:true"],
                                  remove=True)
            self.environment["no_new_privileges"] = "enforced"
            return
        except Exception as exc:
            reason = str(exc)[:200]
        if os.environ.get(ALLOW_NO_NNP_ENV) == "1":
            logger.warning("no-new-privileges unsupported on this host; disabled by %s=1", ALLOW_NO_NNP_ENV)
            self.no_new_privileges = False
            self.environment["no_new_privileges"] = (
                "NOT ENFORCED: host rejected it (%s); disabled by explicit opt-out %s=1"
                % (reason, ALLOW_NO_NNP_ENV))
            return
        raise SandboxError(
            "This Docker host cannot run containers with no-new-privileges (%s). "
            "Set %s=1 to run without that control; the report will record it."
            % (reason, ALLOW_NO_NNP_ENV))

    def _run_chunk(self, side: str, source: str, cases: list[Case]) -> dict[str, CaseResult]:
        client = self._docker()
        image = self.images[side]
        workdir = Path(tempfile.mkdtemp(prefix="run-", dir=scratch_root()))
        workdir.chmod(0o755)
        container = None
        stdout = ""
        stderr = ""
        failure: str | None = None
        try:
            # Stage private copies so the mount works wherever the caller's
            # directory lives, and nothing in the container can see siblings.
            staged_source = workdir / "source"
            staged_db = workdir / "fixture_db"
            shutil.copytree(source, staged_source, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.db"))
            staged_db.mkdir()
            for name in ("schema.sql", "seed_data.sql"):
                shutil.copy2(Path(self.fixture_db_dir) / name, staged_db / name)
            for root in (staged_source, staged_db):
                for path in [root, *root.rglob("*")]:
                    path.chmod(0o755 if path.is_dir() else 0o644)
            staged_harness = workdir / "harness"
            shutil.copytree(HARNESS_DIR, staged_harness, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for path in [staged_harness, *staged_harness.rglob("*")]:
                path.chmod(0o755 if path.is_dir() else 0o644)
            input_dir = workdir / "input"
            input_dir.mkdir(mode=0o755)
            payload = {"cases": [c.model_dump() for c in cases]}
            (input_dir / "cases.json").write_text(json.dumps(payload, default=repr))
            (input_dir / "cases.json").chmod(0o644)
            mounts = [
                "%s:/source:ro" % staged_source,
                "%s:/fixture_db:ro" % staged_db,
                "%s:/harness:ro" % staged_harness,
                "%s:/input:ro" % input_dir,
            ]
            harness, network, extra_env = "harness.py", "none", None
            if side == "modern" and self.modern_runtime == "postgres-app":
                pg = self._postgres()
                harness, network, extra_env = "harness_pg.py", pg["network"].name, {"VERIFY_PG_SERVER": pg["url"]}
            try:
                container = client.containers.run(
                    **container_config(image, mounts, self.no_new_privileges, harness, network, extra_env))
            except Exception as exc:
                raise SandboxError("could not start %s container: %s" % (side, exc)) from exc
            try:
                container.wait(timeout=CHUNK_TIMEOUT_S)
            except Exception:
                failure = "chunk exceeded %d s and was killed" % CHUNK_TIMEOUT_S
                try:
                    container.kill()
                except Exception:
                    pass
            stdout = container.logs(stdout=True, stderr=False)[:MAX_STDOUT_BYTES].decode("utf-8", "replace")
            stderr = container.logs(stdout=False, stderr=True)[-MAX_STDERR_BYTES:].decode("utf-8", "replace")
            try:
                container.reload()
                state = container.attrs.get("State", {})
                if state.get("OOMKilled"):
                    failure = "container OOM-killed (256 MB limit)"
                elif failure is None and state.get("ExitCode") not in (0, None):
                    failure = "container exited %s: %s" % (state.get("ExitCode"), stderr.strip()[-300:])
            except Exception:
                pass
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception:
                    logger.warning("could not remove container")
            shutil.rmtree(workdir, ignore_errors=True)
        return self._parse(cases, stdout, failure)

    @staticmethod
    def _parse(cases: list[Case], stdout: str, failure: str | None) -> dict[str, CaseResult]:
        parsed: dict[str, CaseResult] = {}
        for line in stdout.splitlines():
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            cid = raw.get("case_id")
            if not cid:
                continue
            if raw.get("harness_error"):
                parsed[cid] = CaseResult(case_id=cid, unavailable_reason="harness error: %s" % raw["harness_error"])
                continue
            parsed[cid] = CaseResult(
                case_id=cid,
                duration_ms=float(raw.get("duration_ms", 0.0)),
                steps=[StepResult(**s) for s in raw.get("steps", [])],
                initial_db_state=raw.get("initial_db_state"),
            )
        # Any case without output (kill, OOM, crash) is explicit, never guessed.
        for case in cases:
            if case.case_id not in parsed:
                parsed[case.case_id] = CaseResult(
                    case_id=case.case_id,
                    unavailable_reason=failure or "no result produced by harness",
                )
        return parsed
