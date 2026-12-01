from beacon.ttlcache import TTLCache


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_entries_expire_after_the_ttl() -> None:
    clock = FakeClock()
    cache: TTLCache[str, int] = TTLCache(ttl_seconds=60, max_entries=10, clock=clock)
    cache.set("a", 1)
    clock.now = 59.9
    assert cache.get("a") == 1
    clock.now = 60
    assert cache.get("a") is None
    assert len(cache) == 0


def test_least_recently_used_entry_is_evicted_when_full() -> None:
    cache: TTLCache[str, int] = TTLCache(ttl_seconds=60, max_entries=2, clock=FakeClock())
    cache.set("a", 1)
    cache.set("b", 2)
    cache.get("a")  # "b" is now the least recently used
    cache.set("c", 3)
    assert (cache.get("a"), cache.get("b"), cache.get("c")) == (1, None, 3)


def test_a_zero_ttl_disables_caching() -> None:
    cache: TTLCache[str, int] = TTLCache(ttl_seconds=0, max_entries=10)
    cache.set("a", 1)
    assert cache.get("a") is None
