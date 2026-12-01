"""Run the k6 HTTP ingest benchmark end to end, from the host.

    uv run python -m bench.run_http

1. creates a load-test site and write key (inside the compose network),
2. runs k6 for 60 s at batch size 1 and at batch size 100 against the `api` container,
3. writes bench/results/http_ingest.json and deletes the load-test site's data.

Uses subprocess + `docker compose` so it works the same on Windows and Linux.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

RESULTS = Path(__file__).parent / "results"
BATCH_SIZES = (1, 100)
VUS = 32
DURATION = "60s"


def compose(*args: str, capture: bool = False) -> str:
    command = ["docker", "compose", "--profile", "bench", *args]
    completed = subprocess.run(command, check=True, text=True, capture_output=capture)  # noqa: S603
    return completed.stdout if capture else ""


def summarise(batch: int, k6_stdout: str) -> dict[str, Any]:
    summary_line = next(line for line in reversed(k6_stdout.splitlines()) if line.startswith("{"))
    data = json.loads(summary_line)
    metrics = data["metrics"]
    seconds = data["state"]["testRunDurationMs"] / 1000
    duration = metrics["http_req_duration"]["values"]
    accepted = metrics.get("events_accepted", {}).get("values", {}).get("count", 0)
    return {
        "batch_size": batch,
        "vus": VUS,
        "duration_s": round(seconds, 1),
        "requests": metrics["http_reqs"]["values"]["count"],
        "requests_per_s": round(metrics["http_reqs"]["values"]["rate"], 1),
        "events_accepted": accepted,
        "events_per_s": round(accepted / seconds, 1),
        "latency_ms": {key: round(duration[key], 2) for key in ("med", "p(95)", "p(99)", "max")},
        "error_rate": metrics["http_req_failed"]["values"]["rate"],
    }


def main() -> None:
    compose("up", "-d", "--build", "--wait", "api")  # never benchmark a stale image
    setup = json.loads(
        compose("run", "--rm", "-T", "bench", "python", "-m", "bench.http_setup", capture=True)
        .strip()
        .splitlines()[-1]
    )
    runs = []
    try:
        for batch in BATCH_SIZES:
            print(f"k6: batch size {batch}, {VUS} virtual users, {DURATION}")
            output = compose(
                "run", "--rm", "-T",
                "-e", f"KEY={setup['key']}", "-e", f"BATCH={batch}",
                "-e", f"VUS={VUS}", "-e", f"DURATION={DURATION}",
                "k6", "run", "--quiet", "/bench/k6/ingest.js",
                capture=True,
            )  # fmt: skip
            runs.append(summarise(batch, output))
            print(json.dumps(runs[-1]))
    finally:
        compose(
            "run",
            "--rm",
            "-T",
            "bench",
            "python",
            "-m",
            "bench.http_setup",
            "--cleanup",
            setup["site_id"],
        )

    environment = setup["environment"]
    # Read the limits compose actually applies, instead of repeating them here.
    config = json.loads(compose("config", "--format", "json", capture=True))
    limits = config["services"]["api"]["deploy"]["resources"]["limits"]
    environment["api_container_limits"] = {**limits, "uvicorn_processes": 1}
    (RESULTS / "http_ingest.json").write_text(
        json.dumps(
            {
                "benchmark": "http_ingest",
                "environment": environment,
                "parameters": {"tool": "k6 (grafana/k6:2.4.0)", "executor": "constant-vus"},
                "results": runs,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",  # LF on every OS (.gitattributes)
    )
    print(f"wrote {RESULTS / 'http_ingest.json'}")


if __name__ == "__main__":
    main()
