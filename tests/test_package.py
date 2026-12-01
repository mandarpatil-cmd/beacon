import beacon


def test_version_is_exposed() -> None:
    assert beacon.__version__ == "0.1.0"
