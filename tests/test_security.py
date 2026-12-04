from shady.security import RateLimiter


def test_rate_limit_and_expiry():
    now = [0]
    limiter = RateLimiter(limit=2, window=60, clock=lambda: now[0])
    assert limiter.allow("a")
    assert limiter.allow("a")
    assert not limiter.allow("a")
    now[0] = 60
    assert limiter.allow("a")


def test_client_storage_is_bounded():
    now = [0]
    limiter = RateLimiter(max_clients=1, clock=lambda: now[0])
    assert limiter.allow("a")
    assert not limiter.allow("b")
    now[0] = 60
    assert limiter.allow("b")
