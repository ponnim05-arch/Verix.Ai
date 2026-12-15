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


# --- I2: per-IP limit, client IP, document cap, OCR job cap ---

from app.limits import (  # noqa: E402
    client_ip,
    ip_limit_from_env,
    max_docs_from_env,
    max_ocr_jobs_from_env,
)


@pytest.mark.parametrize(
    "raw,expected", [(None, 60), ("", 60), ("5", 5), ("0", 0), ("abc", 60), ("-1", 60), ("²", 60), ("100000", 60)]
)
def test_ip_limit_from_env(raw, expected):
    env = {} if raw is None else {"VERIX_UPLOADS_PER_IP_10MIN": raw}
    assert ip_limit_from_env(env) == expected


@pytest.mark.parametrize("raw,expected", [(None, 200), ("50", 50), ("0", 0), ("x", 200), ("-4", 200)])
def test_max_docs_from_env(raw, expected):
    env = {} if raw is None else {"VERIX_MAX_DOCS_PER_WORKSPACE": raw}
    assert max_docs_from_env(env) == expected


@pytest.mark.parametrize("raw,expected", [(None, 2), ("1", 1), ("4", 4), ("0", 2), ("x", 2), ("99", 2)])
def test_max_ocr_jobs_from_env(raw, expected):
    env = {} if raw is None else {"VERIX_MAX_OCR_JOBS": raw}
    assert max_ocr_jobs_from_env(env) == expected


def test_a_non_ascii_digit_setting_does_not_crash():
    assert limit_from_env({"VERIX_UPLOADS_PER_10MIN": "²"}) == 20
    assert limit_from_env({"VERIX_UPLOADS_PER_10MIN": "٥"}) == 20


def test_client_ip_ignores_the_forwarded_header_unless_the_proxy_is_trusted():
    assert client_ip("10.0.0.1", "6.6.6.6", trust_proxy=False) == "10.0.0.1"
    assert client_ip("10.0.0.1", "1.2.3.4, 6.6.6.6", trust_proxy=True) == "6.6.6.6"  # the last entry
    assert client_ip("10.0.0.1", " 6.6.6.6 ", trust_proxy=True) == "6.6.6.6"
    assert client_ip("10.0.0.1", None, trust_proxy=True) == "10.0.0.1"
    assert client_ip("10.0.0.1", "not an ip", trust_proxy=True) == "10.0.0.1"
    assert client_ip(None, None, trust_proxy=False) == "unknown"
    assert client_ip("10.0.0.1", "::1", trust_proxy=True) == "::1"


def test_recovery_settings_from_env():
    from app.limits import (
        manual_recovery_attempts_from_env, max_recovery_runs_from_env, recoveries_limit_from_env,
        recovery_attempts_from_env,
    )

    assert recovery_attempts_from_env({}) == 3
    assert manual_recovery_attempts_from_env({}) == 5
    assert max_recovery_runs_from_env({}) == 3
    assert recoveries_limit_from_env({}) == 30
    assert recovery_attempts_from_env({"VERIX_RECOVERY_ATTEMPTS": "2"}) == 2
    assert manual_recovery_attempts_from_env({"VERIX_MANUAL_RECOVERY_ATTEMPTS": "4"}) == 4
    assert max_recovery_runs_from_env({"VERIX_MAX_RECOVERY_RUNS": "7"}) == 7
    assert recoveries_limit_from_env({"VERIX_RECOVERIES_PER_10MIN": "0"}) == 0
    for bad in ("", "x", "-1", "0", "99", "２"):  # a recovery needs at least one attempt, at most 10
        assert recovery_attempts_from_env({"VERIX_RECOVERY_ATTEMPTS": bad}) == 3
        assert manual_recovery_attempts_from_env({"VERIX_MANUAL_RECOVERY_ATTEMPTS": bad}) == 5
    for bad in ("", "x", "-1", "0", "9999"):
        assert max_recovery_runs_from_env({"VERIX_MAX_RECOVERY_RUNS": bad}) == 3
