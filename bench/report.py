"""Generate BENCHMARKS.md from the committed result files in bench/results/.

Run: uv run python -m bench.report

Numbers are never typed by hand: this script is the only writer of BENCHMARKS.md.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

RESULTS = Path(__file__).parent / "results"
OUTPUT = Path(__file__).resolve().parents[1] / "BENCHMARKS.md"


def _environment(env: dict[str, Any]) -> list[str]:
    machine, db = env["machine"], env["database"]
    limits = db["container_limits"]
    return [
        f"*Recorded {env['recorded_at']} at commit `{env['git_commit'][:12]}` on "
        f"{machine['cpu_model']} ({machine['logical_cpus_visible']} logical CPUs and "
        f"{machine['memory_gb_visible']} GB visible to Docker). Database container limited "
        f"to {limits['cpus']} CPUs / {limits['memory']}; PostgreSQL {db['postgres']}, "
        f"TimescaleDB {db['timescaledb']}, shared_buffers {db['shared_buffers']}.*",
        "",
    ]


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    align = ["---" if i == 0 else "---:" for i in range(len(headers))]
    return [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(align) + " |",
        *("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows),
        "",
    ]


def write_strategies(data: dict[str, Any]) -> list[str]:
    params = data["parameters"]
    lines = [
        "## Write strategies (database level)",
        "",
        "One connection; each batch in its own transaction, timed from BEGIN to COMMIT. "
        f"{params['repetitions']} repetitions per cell in shuffled order after "
        f"{params['warmup_batches']} warm-up batches. Throughput = batch size / latency. "
        "Source: `bench/write_strategies.py`.",
        "",
        *_environment(data["environment"]),
    ]
    rows = sorted(data["results"], key=lambda r: (r["batch_size"], -r["events_per_s_at_median"]))
    lines += _table(
        [
            "Batch",
            "Strategy",
            "Batches",
            "Median ms",
            "p95 ms",
            "Events/s (median)",
            "Events/s (p95)",
        ],
        [
            [
                r["batch_size"],
                r["strategy"],
                r["batches"],
                f"{r['median_ms']:.2f}",
                f"{r['p95_ms']:.2f}",
                f"{r['events_per_s_at_median']:,}",
                f"{r['events_per_s_at_p95']:,}",
            ]
            for r in rows
        ],
    )
    return lines


def http_ingest(data: dict[str, Any]) -> list[str]:
    limits = data["environment"]["api_container_limits"]
    lines = [
        "## HTTP ingest (end to end)",
        "",
        f"k6 (`bench/k6/ingest.js`, {data['parameters']['tool']}) inside the compose network: "
        "constant virtual users sending back-to-back `POST /v1/events` requests (text/plain, "
        f"one fresh event_id per event). API container: {limits.get('cpus')} CPU, "
        f"{limits.get('memory')} bytes of memory, one uvicorn process. "
        "Source: `bench/run_http.py`.",
        "",
        *_environment(data["environment"]),
    ]
    lines += _table(
        [
            "Batch",
            "Virtual users",
            "Requests/s",
            "Events/s",
            "p50 ms",
            "p95 ms",
            "p99 ms",
            "Errors",
        ],
        [
            [
                r["batch_size"],
                r["vus"],
                f"{r['requests_per_s']:,}",
                f"{r['events_per_s']:,}",
                r["latency_ms"]["med"],
                r["latency_ms"]["p(95)"],
                r["latency_ms"]["p(99)"],
                f"{r['error_rate']:.2%}",
            ]
            for r in data["results"]
        ],
    )
    return lines


def _mb(size: int) -> str:
    return f"{size / 1024**2:,.0f} MB"


def queries(data: dict[str, Any]) -> list[str]:
    dataset, storage, q = data["dataset"], data["storage"], data["queries"]
    before, after = storage["before_compression"], storage["after_compression"]
    results = q["results"]
    lines = [
        "## Query latency: raw events vs continuous aggregates",
        "",
        f"{dataset['rows']:,} events over {dataset['days']} days across {dataset['sites']} sites "
        f"({dataset['chunks']} daily chunks), seeded with SQL `generate_series` and skewed "
        f"traffic ({dataset['skew']}); the busiest site has {dataset['busiest_site_rows']:,} "
        f"events ({dataset['busiest_site_share']:.1%}). Window: "
        f"{q['window']}. Median and p95 of {q['measured_runs']} runs after "
        f"{q['warmup_runs']} warm-up runs. Raw and aggregate queries compute the same thing "
        "(visitors = sum of daily distinct visitors). Source: `bench/queries.py`; plans in "
        "`bench/results/explain/`.",
        "",
        *_environment(data["environment"]),
    ]
    rows = []
    for query in ("timeseries_30d", "top_paths_30d"):
        raw, agg = results[f"{query}_raw"], results[f"{query}_aggregate"]
        rows.append(
            [
                query,
                raw["median_ms"],
                raw["p95_ms"],
                agg["median_ms"],
                agg["p95_ms"],
                f"{raw['median_ms'] / agg['median_ms']:.1f}x",
                "yes" if q["raw_and_aggregate_answers_match"][query] else "**no**",
            ]
        )
    lines += _table(
        ["Query", "Raw median ms", "Raw p95 ms", "Aggregate median ms", "Aggregate p95 ms",
         "Speed-up (median)", "Same answer"],
        rows,
    )  # fmt: skip
    lines += [
        "## Storage",
        "",
        f"The same dataset, before and after compressing the {storage['chunks_compressed']} "
        "chunks older than 7 days (what the columnstore policy does). "
        f"Seeding took {data['timings_s']['seed_s']} s, refreshing all eight aggregates "
        f"{data['timings_s']['refresh_all_aggregates_s']} s and compressing "
        f"{data['timings_s']['compress_s']} s.",
        "",
    ]
    parts = ("table_bytes", "index_bytes", "toast_bytes", "total_bytes")
    lines += _table(
        ["", "Table", "Indexes", "TOAST", "Total"],
        [
            ["Before compression", *(_mb(before[k]) for k in parts)],
            ["After compression", *(_mb(after[k]) for k in parts)],
        ],
    )
    lines += [f"Total size ratio: **{storage['total_ratio']}x** smaller after compression.", ""]
    return lines


RENDERERS: dict[str, Callable[[dict[str, Any]], list[str]]] = {
    "write_strategies": write_strategies,
    "http_ingest": http_ingest,
    "queries": queries,
}


def render() -> str:
    lines = [
        "# Benchmarks",
        "",
        "Generated by `bench/report.py` from the JSON files in `bench/results/`; do not edit "
        "by hand. Each section states the machine and limits it was measured with. These are "
        "single-machine numbers from a laptop running Docker Desktop, useful for comparing "
        "approaches with each other, not as capacity guarantees.",
        "",
    ]
    for name, renderer in RENDERERS.items():
        path = RESULTS / f"{name}.json"
        if path.exists():
            lines += renderer(json.loads(path.read_text(encoding="utf-8")))
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")
