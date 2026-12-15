import pytest

from app.limits import SlidingWindowLimiter, limit_from_env


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_allows_up_to_the_limit_then_reports_seconds_to_wait():
    clock = Clock()
    limiter = SlidingWindowLimiter(limit=2, window=600, clock=clock)
    assert limiter.hit("a") is None
    clock.now += 10
    assert limiter.hit("a") is None
    clock.now += 10
    assert limiter.hit("a") == 580  # the first hit leaves the window 600 s after it was made


def test_hits_expire_after_the_window():
    clock = Clock()
    limiter = SlidingWindowLimiter(limit=1, window=600, clock=clock)
    assert limiter.hit("a") is None
    assert limiter.hit("a") is not None
    clock.now += 601
    assert limiter.hit("a") is None


def test_keys_are_independent():
    limiter = SlidingWindowLimiter(limit=1, window=600, clock=Clock())
    assert limiter.hit("a") is None
    assert limiter.hit("b") is None
    assert limiter.hit("a") is not None


def test_a_rejected_hit_does_not_extend_the_wait():
    clock = Clock()
    limiter = SlidingWindowLimiter(limit=1, window=600, clock=clock)
    limiter.hit("a")
    clock.now += 100
    assert limiter.hit("a") == 500
    clock.now += 100
    assert limiter.hit("a") == 400


def test_limit_zero_is_off():
    limiter = SlidingWindowLimiter(limit=0, window=600, clock=Clock())
    assert all(limiter.hit("a") is None for _ in range(1000))


def test_retry_after_is_at_least_one_second():
    clock = Clock()
    limiter = SlidingWindowLimiter(limit=1, window=600, clock=clock)
    limiter.hit("a")
    clock.now += 599.9
    assert limiter.hit("a") == 1


def test_idle_keys_are_forgotten():
    clock = Clock()
    limiter = SlidingWindowLimiter(limit=5, window=600, clock=clock, max_keys=3)
    for key in "abc":
        limiter.hit(key)
    clock.now += 700
    limiter.hit("d")
    assert limiter.tracked_keys() == 1


@pytest.mark.parametrize(
    "raw,expected",
    [(None, 20), ("", 20), ("5", 5), ("0", 0), ("abc", 20), ("-3", 20), ("100000", 20)],
)
def test_limit_from_env_falls_back_to_the_default_on_nonsense(raw, expected):
    env = {} if raw is None else {"VERIX_UPLOADS_PER_10MIN": raw}
    assert limit_from_env(env) == expected
