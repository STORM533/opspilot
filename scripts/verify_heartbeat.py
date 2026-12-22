"""In the disposable CI stack, test the real heartbeat alarm without waiting ten minutes."""

import os

import httpx
from compose_rehearsal import API, compose, incident_list, operator_headers, wait_for


def main() -> None:
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("OPSPILOT_LOKI_VOLUME") != "loki-ci":
        raise SystemExit("This exercise is for the disposable CI project only")
    with httpx.Client(timeout=5, headers=operator_headers()) as client:

        def healthy() -> bool:
            return bool(client.get(f"{API}/operations").json()["worker_healthy"])

        wait_for(healthy, "worker heartbeat before interruption")
        prior = {item["id"] for item in incident_list(client)}
        try:
            compose("stop", "opspilot-worker")
            compose(
                "exec",
                "-T",
                "opspilot-db",
                "psql",
                "-U",
                "opspilot",
                "-d",
                "opspilot",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                "UPDATE worker_heartbeat SET seen_at=now()-interval '601 seconds'",
            )
            assert not healthy()

            def firing() -> str | None:
                for item in incident_list(client):
                    if (
                        item["id"] not in prior
                        and item["labels"].get("alertname") == "OpsPilotWorkerSilent"
                        and item["resolved_at"] is None
                    ):
                        return str(item["id"])
                return None

            episode = wait_for(firing, "worker alert from Prometheus via Alertmanager")
        finally:
            compose("start", "opspilot-worker")
        wait_for(healthy, "worker restart")
        wait_for(
            lambda: client.get(f"{API}/incidents/{episode}").json()["resolved_at"],
            "worker alert resolution",
        )
        print(f"Worker silence fired and resolved via Alertmanager for {episode}")


if __name__ == "__main__":
    main()
