"""Guards against configuration drift between files that must agree."""

from pathlib import Path

from tests.helpers import TIMESCALE_IMAGE

ROOT = Path(__file__).resolve().parents[2]


def test_compose_and_tests_use_the_same_timescaledb_image() -> None:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert f"image: {TIMESCALE_IMAGE}" in compose


def test_timescaledb_image_is_pinned() -> None:
    assert "latest" not in TIMESCALE_IMAGE
