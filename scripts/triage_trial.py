"""Blind an operator to the report and compare their time with a Compose capture."""

import argparse
import json
import secrets
from pathlib import Path
from statistics import median
from time import monotonic


def main(paths: list[Path], output: Path) -> None:
    captures = [json.loads(p.read_text()) for p in paths]
    secrets.SystemRandom().shuffle(captures)
    rows = []
    for capture in captures:
        input("Press Enter to see the next alert and its telemetry. ")
        start = monotonic()
        print(capture["alert"])
        for entry in capture["trace"]:
            print(entry["tool"], json.dumps(entry["result"], indent=2))
        answer = input("Cause code? ").strip()
        elapsed = monotonic() - start
        rows.append(
            dict(
                scenario=capture["scenario"],
                manual_seconds=round(elapsed, 3),
                manual_correct=answer == capture["expected_cause"],
                provider=capture["provider"],
                agent_seconds=capture["triage_seconds"],
                agent_correct=capture["report"]["cause_code"] == capture["expected_cause"],
            )
        )
    result = dict(
        cases=rows,
        median_manual_seconds=median(r["manual_seconds"] for r in rows),
        median_agent_seconds=median(r["agent_seconds"] for r in rows),
    )
    with output.open("x") as handle:
        json.dump(result, handle, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="+")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    main(args.captures, args.output)
