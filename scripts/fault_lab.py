"""Capture bounded Linux fault probes in disposable resources. No external targets."""

import asyncio
import contextlib
import json
import resource
import sqlite3
import ssl
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from sqlalchemy import create_engine
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.pool import QueuePool
from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve


def expired_tls(directory: Path) -> int:
    key = ed25519.Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
        .not_valid_before(now - timedelta(days=5))
        .not_valid_after(now - timedelta(days=1))
        .sign(key, None)
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path = directory / "test.pem"
    path.write_bytes(
        pem
        + key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(path)
    client = ssl.create_default_context(cadata=pem.decode())
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    remote_in, remote_out = ssl.MemoryBIO(), ssl.MemoryBIO()
    browser = client.wrap_bio(incoming, outgoing, server_hostname="localhost")
    proxy = server.wrap_bio(remote_in, remote_out, server_side=True)
    for _ in range(4):
        try:
            browser.do_handshake()
        except ssl.SSLCertVerificationError as exc:
            if exc.verify_code == 10:
                return 1
            raise
        except ssl.SSLWantReadError:
            remote_in.write(outgoing.read())
        with contextlib.suppress(ssl.SSLWantReadError):
            proxy.do_handshake()
        incoming.write(remote_out.read())
    raise RuntimeError("Expected expired certificate")


async def sockets() -> int:
    active = 0

    async def handle(ws: ServerConnection) -> None:
        nonlocal active
        if active >= 2:
            await ws.send("limited")
            return
        active += 1
        try:
            await ws.send("connected")
            await ws.wait_closed()
        finally:
            active -= 1

    async with serve(handle, "127.0.0.1", 0) as server, contextlib.AsyncExitStack() as stack:
        port = server.sockets[0].getsockname()[1]
        statuses = []
        for _ in range(5):
            ws = await stack.enter_async_context(connect(f"ws://127.0.0.1:{port}", proxy=None))
            statuses.append(await asyncio.wait_for(ws.recv(), 2))
        return statuses.count("limited")


def capture(directory: Path, only: str | None = None) -> list[dict[str, Any]]:
    rows = []

    def record(metric: str, value: int, cause: str, observation: str) -> None:
        if value <= 0:
            raise RuntimeError(f"Fault did not occur: {metric}")
        rows.append(
            dict(
                alert="Lab" + metric.title().replace("_", ""),
                metric=metric,
                samples=[str(value)],
                expected=cause,
                observation=observation,
            )
        )

    control = 0
    if only is None or only in ("pool_timeouts",):
        pool = create_engine(
            "sqlite://", poolclass=QueuePool, pool_size=1, max_overflow=0, pool_timeout=0.02
        )
        timeouts = 0
        with pool.connect():
            for _ in range(2):
                try:
                    with pool.connect():
                        pass
                except PoolTimeout:
                    timeouts += 1
        with pool.connect() as healthy:
            control = int(healthy.exec_driver_sql("select 1").scalar() != 1)
        pool.dispose()
        record(
            "pool_timeouts",
            timeouts,
            "pool_exhausted",
            "Single connection busy, checkout timed out",
        )

    if only is None or only in ("unindexed_scans", "storage_full_errors"):
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute("create table events (id integer)")
            db.executemany("insert into events values (?)", ((i,) for i in range(5000)))
            db.execute("create index lookup on events(id)")
            ticks = []
            db.set_progress_handler(lambda: ticks.append(1), 100)
            db.execute("select * from events where id=404").fetchall()
            indexed = len(ticks)
            db.execute("drop index lookup")
            ticks.clear()
            db.execute("select * from events where id=404").fetchall()
            record(
                "unindexed_scans",
                int(len(ticks) > indexed + 100),
                "slow_query",
                "Dropping the index added over 10,000 SQLite instructions",
            )
            db.execute("pragma max_page_count=32")
            try:
                db.execute("insert into events values (zeroblob(262144))")
            except sqlite3.OperationalError as exc:
                record(
                    "storage_full_errors",
                    int(exc.sqlite_errorcode == sqlite3.SQLITE_FULL),
                    "disk_full",
                    "SQLite page quota refused a write",
                )
            else:
                raise RuntimeError("Quota did not block write")

    def child(code: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", "-c", code],
            cwd=directory,
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )

    if only is None or only in ("startup_config_errors",):
        startup = "import os; print(os.environ['SERVICE_CONFIG'])"
        child(startup, SERVICE_CONFIG="ok").check_returncode()
        failures = sum("KeyError: 'SERVICE_CONFIG'" in child(startup).stderr for _ in range(3))
        record(
            "startup_config_errors", failures, "bad_deploy", "New revision missing SERVICE_CONFIG"
        )
    if only is None or only in ("retained_allocations",):
        memory = child("""import tracemalloc
tracemalloc.start()
buffers=[]
for _ in range(4):
    buffers.append(bytearray(1024*1024))
print(tracemalloc.get_traced_memory()[0]//1048576)""")
        record(
            "retained_allocations",
            int(memory.stdout),
            "memory_growth",
            "Retained MiB after four batches",
        )
    if only is None or only in ("cpu_limit_hits",):
        cpu = child(f"""import resource
resource.setrlimit({resource.RLIMIT_CPU}, (1,2))
while True: pass""")
        import signal

        record(
            "cpu_limit_hits",
            int(cpu.returncode == -signal.SIGXCPU),
            "cpu_saturation",
            "Child received SIGXCPU after one CPU second",
        )
    if only is None or only in ("expired_tls_errors",):
        record(
            "expired_tls_errors",
            expired_tls(directory),
            "expired_certificate",
            "Trusted test endpoint failed TLS verification with code 10",
        )
    if only is None or only in ("socket_overflows",):
        record(
            "socket_overflows",
            asyncio.run(sockets()),
            "websocket_spike",
            "Loopback WebSocket admission limit reached",
        )
    if only is None or only in ("upstream_429s",):
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(429))) as client:
            limited = sum(
                client.get("https://provider.invalid").status_code == 429 for _ in range(3)
            )
        record(
            "upstream_429s",
            limited,
            "upstream_rate_limit",
            "Mock provider returned 429 for three attempts",
        )
    if only == "healthy":
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            control = int(db.execute("select 1").fetchone() != (1,))
    if only is None or only == "healthy":
        rows.append(
            dict(
                alert="LabPoolTimeouts",
                metric="pool_timeouts",
                samples=[str(control)],
                expected="unknown",
                observation="Healthy control",
            )
        )
    if only and only != "healthy":
        return [row for row in rows if row["metric"] == only]
    return rows


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        captures = capture(Path(folder))
    print(json.dumps(captures, indent=2))
