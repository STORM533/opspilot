"""Run the audit matrix in a new, disposable namespace on a dedicated test cluster."""

import argparse
import contextlib
import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
args = argparse.ArgumentParser(description=__doc__)
args.add_argument("platform", choices=["kind", "k3s"])
args.add_argument("output", type=Path)
args.add_argument("--context", required=True)
args.add_argument("--repeat", type=int, choices=range(1, 6), default=1)
options = args.parse_args()
ns = "opspilot-" + options.platform
cmd = ["kubectl", "--context", options.context, "-n", ns]
options.output.mkdir(parents=True, exist_ok=False)
token = secrets.token_hex(32)


def k(*params, data=None):
    return subprocess.check_output(cmd + list(params), text=True, input=data, timeout=260).strip()


def create(name, **values):
    k(
        "create",
        "-f",
        "-",
        data=json.dumps(
            dict(apiVersion="v1", kind="Secret", metadata={"name": name}, stringData=values)
        ),
    )


def get(path):
    req = urllib.request.Request(
        "http://127.0.0.1:18000" + path, headers={"Authorization": "Bearer " + token}
    )
    with urllib.request.urlopen(req, timeout=4) as r:
        return json.load(r)


def wait(check, label, timeout=100):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(1)
    raise TimeoutError(label)


def set_probe(value):
    k(
        "exec",
        "deploy/lab",
        "--",
        ".venv/bin/python",
        "-c",
        "import os,sys;open('/tmp/next','w').write(sys.argv[1]);"
        "os.replace('/tmp/next','/tmp/probe')",
        value,
    )


def redis(replicas):
    k("scale", "deployment/target-redis", f"--replicas={replicas}")


def latency(row, field):
    return round(
        (
            datetime.fromisoformat(row["finished_at"]) - datetime.fromisoformat(row[field])
        ).total_seconds(),
        3,
    )


def trial(case, rep):
    cause = case["expected"]
    print("Testing", rep, cause, flush=True)
    prior = {r["id"] for r in get("/incidents?limit=100")}
    is_redis = cause == "redis_unavailable"
    started = datetime.now(UTC).isoformat()
    try:
        if is_redis:
            redis(0)
        else:
            set_probe("healthy" if cause == "unknown" else case["metric"])

        def reported():
            return next(
                (
                    r
                    for r in get("/incidents?limit=100")
                    if r["id"] not in prior
                    and r["labels"]["alertname"] == case["alert"]
                    and r["report"]
                ),
                None,
            )

        row = wait(reported, case["alert"])
        trace = get(f"/runs/{row['id']}/trace")
    finally:
        if is_redis:
            redis(1)
            k("rollout", "status", "deployment/target-redis", "--timeout=90s")
        else:
            set_probe("")

    resolved = wait(lambda: get(f"/incidents/{row['id']}")["resolved_at"], "resolution")
    metric = next(t["result"] for t in trace if t["tool"] == "metrics")
    if (
        row["report"]["cause_code"] != cause
        or metric.get("metric") != case["metric"]
        or metric.get("values") != case["samples"]
        or not row["report"]["evidence"]
        and cause != "unknown"
    ):
        raise ValueError((cause, row["report"]["cause_code"], metric))
    if cause == "unknown" and not row["report"]["escalate"]:
        raise ValueError("Decoy not escalated")
    capture = dict(
        scenario=cause,
        expected_cause=cause,
        alert=case["alert"],
        trace=trace,
        injected_at=started,
        resolved_at=resolved,
        repetition=rep,
        triage_seconds=latency(row, "received_at"),
        alert_to_report_seconds=latency(row, "started_at"),
        **{
            key: row[key]
            for key in (
                "provider",
                "model",
                "report",
                "steps",
                "tokens",
                "cost_usd",
                "received_at",
                "started_at",
                "finished_at",
            )
        },
    )
    (options.output / f"{rep}-{cause}.json").write_text(json.dumps(capture, indent=2))
    return capture


@contextlib.contextmanager
def forward():
    with subprocess.Popen(
        cmd + ["port-forward", "svc/opspilot", "18000:8000"], stdout=subprocess.DEVNULL
    ) as proc:
        try:
            wait(lambda: get("/session").get("actor") == "operator", "API")
            yield
        finally:
            proc.terminate()


def run():
    password = secrets.token_hex(24)
    create(
        "database",
        password=password,
        url=f"postgresql+psycopg://opspilot:{password}@opspilot-db:5432/opspilot",
    )
    create("operator", token=token)
    for name in ["metrics", "webhook"]:
        create(name, token=secrets.token_hex(32))
    k("apply", "-k", str(ROOT / "deploy/k8s" / options.platform))
    k("wait", "--for=condition=Available", "deploy", "--all", "--timeout=240s")
    cases = json.loads((ROOT / "app/lab.json").read_text())
    cases.insert(
        2,
        dict(
            alert="MessagingRedisDown", metric="redis", samples=["0"], expected="redis_unavailable"
        ),
    )
    with forward():
        wait(lambda: get("/operations")["worker_healthy"], "worker")
        captures = [trial(c, rep + 1) for rep in range(options.repeat) for c in cases]
    # Exercise rollback of a failed API revision using a deliberately invalid readiness path.
    path = "/spec/template/spec/containers/0/readinessProbe/httpGet/path"
    patch = json.dumps([dict(op="replace", path=path, value="/missing")])
    k("patch", "deploy/opspilot", "--type=json", "-p", patch)
    try:
        k("rollout", "status", "deployment/opspilot", "--timeout=20s")
    except subprocess.CalledProcessError:
        pass
    else:
        raise RuntimeError("Faulty revision became ready")
    finally:
        k("rollout", "undo", "deployment/opspilot")
    k("rollout", "status", "deployment/opspilot", "--timeout=120s")
    with forward():
        if len(get("/incidents?limit=100")) < len(captures):
            raise RuntimeError("Incident loss during rollback")
    summary = dict(
        platform=options.platform,
        provider="replay",
        count=len(captures),
        rollback=True,
        revision=os.getenv("REVISION", "local"),
        median_webhook_seconds=median(c["triage_seconds"] for c in captures),
        median_alert_seconds=median(c["alert_to_report_seconds"] for c in captures),
    )
    (options.output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(summary, flush=True)


k("create", "namespace", ns)
try:
    run()
except BaseException:
    print(k("get", "pods", "-o", "wide"), flush=True)
    for app in ["opspilot", "worker", "lab", "prometheus", "alertmanager", "loki"]:
        with contextlib.suppress(subprocess.CalledProcessError):
            print(k("logs", "deploy/" + app, "--tail=6"), flush=True)
    raise
finally:
    k("delete", "namespace", ns, "--timeout=120s")
