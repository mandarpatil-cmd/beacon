import pytest

from beacon.keys import LOOKUP_CHARS, KeyKind, generate_key, hash_key, parse_key, verify_key


@pytest.mark.parametrize(("kind", "start"), [(KeyKind.WRITE, "bcn_w_"), (KeyKind.READ, "bcn_r_")])
def test_generated_keys_carry_their_kind_and_a_lookup_prefix(kind: KeyKind, start: str) -> None:
    key = generate_key(kind)
    assert key.plaintext.startswith(start)
    assert len(key.plaintext) == len(start) + 43
    assert key.prefix == key.plaintext[: len(start) + LOOKUP_CHARS]
    assert key.key_hash == hash_key(key.plaintext)


def test_generated_keys_are_unique() -> None:
    assert len({generate_key(KeyKind.WRITE).plaintext for _ in range(1000)}) == 1000


def test_parse_returns_kind_and_prefix() -> None:
    key = generate_key(KeyKind.READ)
    parsed = parse_key(key.plaintext)
    assert parsed is not None
    assert (parsed.kind, parsed.prefix) == (KeyKind.READ, key.prefix)


@pytest.mark.parametrize(
    "candidate",
    ["", "bcn_w_short", "bcn_x_" + "a" * 43, "xxx_w_" + "a" * 43, "bcn_w_" + "a" * 42 + "!"],
)
def test_parse_rejects_anything_that_is_not_a_key(candidate: str) -> None:
    assert parse_key(candidate) is None


def test_verify_accepts_only_the_exact_key() -> None:
    key = generate_key(KeyKind.WRITE)
    assert verify_key(key.plaintext, key.key_hash)
    tampered = key.plaintext[:-1] + ("A" if key.plaintext[-1] != "A" else "B")
    assert not verify_key(tampered, key.key_hash)
