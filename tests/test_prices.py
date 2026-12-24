"""Test for the screener's daily price job (pipeline/prices.py): Massive refusing a day whose bars are not out yet must
not throw away the days already saved, nor send the job to Twelve Data for every company. Synthetic, no network.
Run: python tests/test_prices.py"""
import contextlib, io, json, sys, tempfile, urllib.error
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import prices as P  # noqa: E402


def run_case(refuse_from, splits_fail=False):
    """Massive answers every weekday before refuse_from and refuses (HTTP 403) from refuse_from on."""
    today = date.today()
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        if "/splits" in url:
            if splits_fail:
                raise urllib.error.HTTPError(url, 500, "Server Error", None, None)
            return {"results": []}
        d = url.split("/stocks/")[1].split("?")[0]
        if d >= refuse_from.isoformat():
            raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
        return {"results": [{"T": "AAA", "c": 10.0}, {"T": "SPY", "c": 500.0}]}

    with tempfile.TemporaryDirectory() as tmp:
        old = (P.get, P.MK, P.PDIR, P.STATE, P.ROOT, P.time.sleep)
        P.get, P.MK, P.PDIR, P.ROOT = fake_get, "k", Path(tmp) / "prices", Path(tmp)
        P.STATE, P.time.sleep = Path(tmp) / "state.json", (lambda s: None)
        try:
            st = {"done": {}, "failed": {}, "massive_last": (today - timedelta(days=8)).isoformat()}
            uni = [{"cik": "111", "ticker": "AAA", "price_source": "twelvedata"}]
            with contextlib.redirect_stdout(io.StringIO()):
                updated = P.massive_daily(st, uni)
            files = sorted(p.name for p in P.PDIR.iterdir()) if P.PDIR.exists() else []
        finally:
            P.get, P.MK, P.PDIR, P.STATE, P.ROOT, P.time.sleep = old
    return updated, st, files, calls


def last_weekday_before(d):
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def test_refused_day_keeps_earlier_days():
    today = date.today()
    updated, st, files, calls = run_case(refuse_from=today)
    assert updated == {"111", "SPY"}, updated                     # no exception; the updated companies come back
    assert st["massive_last"] == last_weekday_before(today).isoformat(), st["massive_last"]
    assert files == ["111.csv", "SPY.csv"], files
    assert any("/splits" in u for u in calls)                     # splits are still read after the stop


def test_refused_from_yesterday():
    today = date.today()
    y = last_weekday_before(today)
    updated, st, files, calls = run_case(refuse_from=y)
    assert updated == {"111", "SPY"} and st["massive_last"] == last_weekday_before(y).isoformat()
    asked = [today - timedelta(days=k) for k in range(7, 0, -1)]                       # days after massive_last
    want = 1 + sum(1 for d in asked if d.weekday() < 5 and d < y)                      # stops at the first refusal
    assert sum("/grouped/" in u for u in calls) == want, (sum("/grouped/" in u for u in calls), want)


def test_splits_failure_keeps_updates():
    updated, st, files, calls = run_case(refuse_from=date.today(), splits_fail=True)
    assert updated == {"111", "SPY"} and "massive_splits_since" not in st


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok", t.__name__)
    print("ALL TESTS PASSED (%d)" % len(tests))
