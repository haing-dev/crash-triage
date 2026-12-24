"""Tests for the fund tracker's price guards, prices from the filings, coverage rule and after-filing return
(pipeline/funds.py). Synthetic data only: no network, no repo data. Run: python tests/test_funds.py"""
import contextlib, csv, io, json, math, os, sys, tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
os.environ["FUNDS_BOOK"] = "biotech"
import funds as F  # noqa: E402

DAYS = []
d = date(2020, 10, 1)
while d <= date(2026, 12, 7):
    if d.weekday() < 5:
        DAYS.append(d.isoformat())
    d += timedelta(days=1)


def path(start, per_day, days=DAYS):
    """Daily closes growing by a fixed rate per trading day."""
    out, p = [], start
    for _ in days:
        out.append(round(p, 6))
        p *= 1 + per_day
    return list(days), out


def reset(ser=None, pst=None, fil=None):
    F._SER.clear()
    F._SER.update(ser or {})
    F._PST = dict(pst or {})
    F._FIL = fil
    F._FIT.clear()
    F._FIXED.clear()
    F._UNI = ({}, {}, {})
    F._NM = ({}, {})
    F._SHO.clear()


def near(a, b, tol=1e-6):
    return a is not None and abs(a - b) <= tol


def px_on(ds, cs, day):
    i = max(k for k, x in enumerate(ds) if x <= day)
    return cs[i]


# ------------------------------------------------------------------------------------------------ price guards
def test_qret_plain_and_stale_start():
    ds, cs = path(10, 0.001)
    reset({"T:AAA": (ds, cs), "SPY": path(100, 0.0003)}, {"AAA": "2026-12-07"})
    a, b = "2023-03-31", "2023-06-30"
    assert near(F.qret("T:AAA", a, b), px_on(ds, cs, b) / px_on(ds, cs, a) - 1)
    assert F.qret(None, a, b) is None and F.qret("T:NOFILE", a, b) is None
    # the file starts after the quarter end: no start price
    k = ds.index("2023-05-01")
    reset({"T:AAA": (ds[k:], cs[k:])}, {"AAA": "2026-12-07"})
    assert F.qret("T:AAA", a, b) is None


def test_qret_two_companies_in_one_file():
    """The Diebold case: a ticker file holding an old company to 2023-07-28 at 0.08 and a new one from 2024-07-26."""
    ds, cs = path(5, -0.004)
    k1, k2 = ds.index("2023-07-28"), ds.index("2024-07-26")
    old = [c * 0.08 / cs[k1] for c in cs[:k1 + 1]]
    new_ds, new_cs = path(40, 0.001, ds[k2:])
    reset({"T:DBD": (ds[:k1 + 1] + new_ds, old + new_cs)}, {"DBD": "2026-12-07"})
    # quarter in which the old company stopped trading: its last close is the exit price
    r = F.qret("T:DBD", "2023-06-30", "2023-09-30")
    assert near(r, 0.08 / px_on(ds[:k1 + 1], old, "2023-06-30") - 1)
    # quarters across the hole: the old code divided 40 by 0.08; now no price
    for a, b in (("2023-09-30", "2023-12-31"), ("2024-03-31", "2024-06-30"), ("2024-06-30", "2024-09-30")):
        assert F.qret("T:DBD", a, b) is None, (a, b)
    # once the new company has a price at the quarter start, its returns count
    assert near(F.qret("T:DBD", "2024-09-30", "2024-12-31"),
                px_on(new_ds, new_cs, "2024-12-31") / px_on(new_ds, new_cs, "2024-09-30") - 1)


def test_qret_stopped_trading_or_just_not_refreshed():
    ds, cs = path(20, 0.0005)
    k = ds.index("2025-02-10")
    a, b = "2024-12-31", "2025-03-31"
    want = cs[k] / px_on(ds, cs, a) - 1
    reset({"T:GONE": (ds[:k + 1], cs[:k + 1])}, {"GONE": "2025-06-01"})       # fetched months later: it had ended
    assert near(F.qret("T:GONE", a, b), want)
    reset({"T:GONE": (ds[:k + 1], cs[:k + 1])}, {"GONE": "none:2025-06-01"})  # vendor dropped the ticker: file is final
    assert near(F.qret("T:GONE", a, b), want)
    reset({"T:GONE": (ds[:k + 1], cs[:k + 1])}, {"GONE": "2025-02-11"})       # fetched the next day: only stale
    assert F.qret("T:GONE", a, b) is None
    reset({"T:GONE": (ds[:k + 1], cs[:k + 1])}, {})                           # never recorded: unknown, no price
    assert F.qret("T:GONE", a, b) is None
    # the screener's own files: complete up to the last SPY day
    reset({"123": (ds[:k + 1], cs[:k + 1]), "SPY": path(100, 0.0003)})
    assert near(F.qret("123", a, b), want)
    # a file that ended before the quarter began says nothing about the quarter
    reset({"T:GONE": (ds[:k + 1], cs[:k + 1])}, {"GONE": "2025-12-01"})
    assert F.qret("T:GONE", "2025-03-31", "2025-06-30") is None


def test_qret_one_day_jumps():
    ds, cs = path(10, 0.0)
    k = ds.index("2024-02-15")
    a, b = "2023-12-31", "2024-03-31"
    up = cs[:k] + [c * 25 for c in cs[k:]]
    reset({"T:X": (ds, up)}, {"X": "2026-12-07"})
    assert F.qret("T:X", a, b) is None                       # 25x in a day: not one security
    crash = cs[:k] + [c * 0.04 for c in cs[k:]]
    reset({"T:X": (ds, crash)}, {"X": "2026-12-07"})
    assert near(F.qret("T:X", a, b), -0.96)                  # a 96% one-day collapse is real in biotech
    wipe = cs[:k] + [c * 0.01 for c in cs[k:]]
    reset({"T:X": (ds, wipe)}, {"X": "2026-12-07"})
    assert F.qret("T:X", a, b) is None                       # 100x down in a day: not one security


def test_aret():
    ds, cs = path(10, 0.001)
    reset({"T:AAA": (ds, cs)}, {"AAA": "2026-12-07"})
    fa, fb = "2024-02-14", "2024-05-15"
    i, j = ds.index("2024-02-15"), ds.index("2024-05-16")
    assert near(F.aret("T:AAA", fa, fb), cs[j] / cs[i] - 1)  # first close AFTER each filing day
    # bought out between the two filings: last close
    k = ds.index("2024-04-02")
    reset({"T:AAA": (ds[:k + 1], cs[:k + 1])}, {"AAA": "2026-12-07"})
    assert near(F.aret("T:AAA", fa, fb), cs[k] / cs[i] - 1)
    # stopped trading before the filing became public: could not be bought
    k = ds.index("2024-02-01")
    reset({"T:AAA": (ds[:k + 1], cs[:k + 1])}, {"AAA": "2026-12-07"})
    assert F.aret("T:AAA", fa, fb) is None
    # file not refreshed since before the second filing: no price
    k = ds.index("2024-04-02")
    reset({"T:AAA": (ds[:k + 1], cs[:k + 1])}, {"AAA": "2024-04-03"})
    assert F.aret("T:AAA", fa, fb) is None


# ------------------------------------------------------------------------------------------------ filings as prices
def fil(prices, shares):
    """Build the cache filing_prices() returns from {cusip: {quarter: {filer: price}}} and share counts."""
    import statistics
    P, N = {}, {}
    for c, dq in prices.items():
        for q, by in dq.items():
            m = statistics.median(by.values())
            n = sum(abs(v / m - 1) <= F.FIL_TOL for v in by.values())
            if len(by) == 1 or n >= 2:
                P.setdefault(c, {})[q] = m
                N.setdefault(c, {})[q] = n
    return P, N, shares


A, B = "2024-03-31", "2024-06-30"


def test_filing_prices_from_files():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rows = {"f1": [["C1", "ONE", "COM", 1000.0, 100.0], ["C1", "ONE", "COM", 500.0, 50.0], ["C2", "TWO", "COM", 300.0, 10.0]],
                "f2": [["C1", "ONE", "COM", 2020.0, 200.0], ["C2", "TWO", "COM", 450.0, 10.0], ["C3", "THREE", "COM", 70.0, 10.0]]}
        for filer, r in rows.items():
            p = root / "funds_x" / "13f" / filer
            p.mkdir(parents=True)
            (p / f"{A}.json").write_text(json.dumps({"period": A, "filed": "2024-05-15", "accession": "x", "rows": r}))
            (p / "_list.json").write_text("[]")
        old = F.DATA
        F.DATA = root
        try:
            reset()
            P, N, SH = F.filing_prices()
        finally:
            F.DATA = old
        assert near(P["C1"][A], 10.05) and N["C1"][A] == 2          # 10.00 and 10.10 agree; rows of one filer are summed
        assert SH["C1"]["f1"][A] == 150.0
        assert "C2" not in P                                         # 30 against 45: two filers that disagree = no price
        assert near(P["C3"][A], 7.0) and N["C3"][A] == 1             # a single filer: kept, marked as one


def test_filing_split_votes():
    def split(ratios, raw):
        reset(fil=({}, {}, {"C": {f"h{i}": {A: 1000.0, B: 1000.0 * r} for i, r in enumerate(ratios)}}))
        return F.filing_split("C", A, B, raw)
    assert split([2.0, 2.0, 0.25, 3.25], 0.437) == 2.0               # IES Holdings 2026: two sat through a 2:1
    assert split([1.0, 1.0, 2.0], 0.55) == 1.0                       # one doubled, two unchanged: a trade, not a split
    assert split([1.199, 1.5, 1.504, 2.672, 5.331], 0.80) is None    # Rein 2026: funds adding half in a financing
    assert split([1.5, 1.5, 0.7], 0.95) is None                      # two exactly on 1.5 but the price did not fall
    assert split([2.0, 1.3, 0.8], 0.52) is None                      # one exact holder and the price halved: unclear
    assert split([2.0, 1.3, 0.8], 0.95) == 1.0                       # one exact holder, price flat: a trade
    assert split([1.7457, 1.8801, 1.9933, 2.1559, 2.1648, 2.3946], 0.576) is None   # Entergy 2024: everyone traded around 2
    assert split([0.1, 0.1, 0.04], 6.0) == 0.1                       # 1:10 reverse split reported under the old CUSIP
    assert split([0.5, 0.5], 1.6) == 1.0                             # two sold exactly half after a rise: not read as 1:2
    assert split([0.0678, 0.07], 13.0) is None                       # Praxis 2023: counts collapse as the price jumps
    assert split([1.2, 0.9, 1.0], 0.7) == 1.0
    assert split([], 0.5) == 1.0


def test_filing_ret_and_row_ret():
    sh = {"C": {"f1": {A: 100.0, B: 100.0}, "f2": {A: 50.0, B: 60.0}}, "S": {"f1": {A: 10.0, B: 10.0}}}
    reset(fil=fil({"C": {A: {"f1": 10.0, "f2": 10.1}, B: {"f1": 12.0, "f2": 12.1}}, "S": {A: {"f1": 5.0}, B: {"f1": 6.0}}}, sh))
    y, n = F.filing_ret("C", A, B)
    assert near(y, 12.05 / 10.05 - 1) and n == 2
    assert F.row_ret("C", None, A, B) == (y, "f")                    # no price file: the filings' price
    y1, n1 = F.filing_ret("S", A, B)
    assert near(y1, 0.2) and n1 == 1
    assert F.row_ret("S", None, A, B) == (None, "")                  # one filer alone is not used
    # a market price wins when it passes the guards
    ds, cs = path(10, 0.002)
    F._SER["T:C"] = (ds, cs)
    F._PST = {"C": "2026-12-07"}
    x, src = F.row_ret("C", "T:C", A, B)
    assert src == "m" and near(x, F.qret("T:C", A, B))
    # out-of-bounds return in the filings (wrong units in one quarter) is refused
    reset(fil=fil({"C": {A: {"f1": 10.0, "f2": 10.0}, B: {"f1": 0.01, "f2": 0.01}}}, {"C": {"f1": {A: 1.0, B: 1.0}}}))
    assert F.filing_ret("C", A, B) == (None, 0)


def quarters(n, first="2021-03-31"):
    qs = [first]
    while len(qs) < n:
        qs.append(F.nextq(qs[-1]))
    return qs


def test_fits_and_repair():
    qs = quarters(12)
    ds, cs = path(10, 0.001)
    ods, ocs = path(50, -0.0007)                                     # an unrelated company
    px = {"C": {q: {"f1": px_on(ds, cs, q), "f2": px_on(ds, cs, q) * 1.01} for q in qs}}
    sh = {"C": {"f1": {q: 100.0 for q in qs}, "f2": {q: 80.0 for q in qs}}}
    reset({"T:RIGHT": (ds, cs), "T:WRONG": (ods, ocs)}, {"RIGHT": "2026-12-07", "WRONG": "2026-12-07"}, fil(px, sh))
    assert F.fits("C", "T:RIGHT") and F.fits("C", "T:RIGHT", proof=True)
    assert not F.fits("C", "T:WRONG")
    assert F.fits("C", "T:NOFILE") and not F.fits("C", "T:NOFILE", proof=True)   # nothing to compare: needs proof only when asked
    # single filer: counts as proof, not as evidence against
    px1 = {"C": {q: {"f1": px_on(ds, cs, q)} for q in qs}}
    reset({"T:RIGHT": (ds, cs), "T:WRONG": (ods, ocs)}, {"RIGHT": "2026-12-07", "WRONG": "2026-12-07"}, fil(px1, sh))
    assert F.fits("C", "T:RIGHT", proof=True) and F.fits("C", "T:WRONG") and not F.fits("C", "T:WRONG", proof=True)
    # a 2:1 split the vendor has not applied: the file falls by half in a day, two holders' counts double
    k = ds.index("2022-08-25")
    raw = cs[:k] + [c / 2 for c in cs[k:]]                           # unadjusted file
    sq = "2022-06-30"
    pxs = {"C": {q: {"f1": px_on(ds, raw, q), "f2": px_on(ds, raw, q)} for q in qs}}
    shs = {"C": {f: {q: (100.0 if q <= sq else 200.0) for q in qs} for f in ("f1", "f2")}}
    reset({"T:SPL": (ds, list(raw))}, {"SPL": "2026-12-07"}, fil(pxs, shs))
    assert F.qret("T:SPL", sq, "2022-09-30") < -0.4                  # before the repair: a false -47%
    F.repair("C", "T:SPL")
    want = px_on(ds, cs, "2022-09-30") / px_on(ds, cs, sq) - 1
    assert near(F.qret("T:SPL", sq, "2022-09-30"), want, 1e-9)
    assert near(F.filing_ret("C", sq, "2022-09-30")[0], want, 1e-9)  # the filings agree once the split is counted
    F.repair("C", "T:SPL")                                           # idempotent
    assert near(F.qret("T:SPL", sq, "2022-09-30"), want, 1e-9)
    # an adjusted file is left alone
    reset({"T:SPL": (ds, list(cs))}, {"SPL": "2026-12-07"}, fil(pxs, shs))
    F.repair("C", "T:SPL")
    assert F._SER["T:SPL"][1] == cs
    # Willis Lease 2026: one holder exactly on 3, the others added on top (3.15x, 3.65x): repaired, tight day match
    raw3 = cs[:k] + [c / 3 for c in cs[k:]]
    px3 = {"C": {q: {"f1": px_on(ds, raw3, q), "f2": px_on(ds, raw3, q)} for q in qs}}
    sh3 = {"C": {f: {q: (100.0 if q <= sq else 100.0 * r) for q in qs} for f, r in (("f1", 3.0), ("f2", 3.148), ("f3", 3.651))}}
    reset({"T:SPL": (ds, list(raw3))}, {"SPL": "2026-12-07"}, fil(px3, sh3))
    assert F.filing_ret("C", sq, "2022-09-30") == (None, 0)          # the filings alone cannot tell: no return from them
    F.repair("C", "T:SPL")
    assert near(F.qret("T:SPL", sq, "2022-09-30"), want, 1e-9)
    # ... but not when another holder's count did not rise with it (one fund trebling its stake after a real fall)
    sh3b = {"C": {f: {q: (100.0 if q <= sq else 100.0 * r) for q in qs} for f, r in (("f1", 3.0), ("f2", 1.3), ("f3", 0.8))}}
    reset({"T:SPL": (ds, list(raw3))}, {"SPL": "2026-12-07"}, fil(px3, sh3b))
    F.repair("C", "T:SPL")
    assert F._SER["T:SPL"][1] == raw3
    # Mueller Industries 2026: the file drops to half in a day, the filers' quarter-end price and share counts do not
    pxm = {"C": {q: {"f1": px_on(ds, cs, q), "f2": px_on(ds, cs, q) * 1.004} for q in qs}}
    shm = {"C": {"f1": {q: 100.0 for q in qs}, "f2": {q: 97.0 for q in qs}}}
    reset({"T:SPL": (ds, list(raw))}, {"SPL": "2026-12-07"}, fil(pxm, shm))
    assert F.qret("T:SPL", sq, "2022-09-30") < -0.4
    F.repair("C", "T:SPL")
    assert near(F.qret("T:SPL", sq, "2022-09-30"), want, 1e-9)
    # a real one-day halving shows in the filers' prices too: nothing to repair
    crash = cs[:k] + [c / 2 for c in cs[k:]]
    pxc = {"C": {q: {"f1": px_on(ds, crash, q), "f2": px_on(ds, crash, q)} for q in qs}}
    reset({"T:SPL": (ds, list(crash))}, {"SPL": "2026-12-07"}, fil(pxc, shm))
    F.repair("C", "T:SPL")
    assert F._SER["T:SPL"][1] == crash and F.qret("T:SPL", sq, "2022-09-30") < -0.4


# ------------------------------------------------------------------------------------------------ whole build
def test_build_end_to_end():
    """Four funds over 21 quarter-end filings. AAA: daily prices. DDD: no ticker, priced from the filings (two
    filers). EEE: no ticker, one filer (unpriced). CCC: a ticker file that holds another company before 2024."""
    qs = quarters(24, "2020-12-31")                                   # 2020-12-31 .. 2026-09-30
    spy, xbi = path(100, 0.0004), path(100, 0.0001)
    aaa, bbb = path(10, 0.0012), path(30, 0.0002)
    ddd = path(8, 0.0009)                                             # true prices of the unlisted DDD (filings only)
    eee = path(5, 0.0030)
    ccc_new = path(40, 0.001, DAYS[DAYS.index("2024-07-26"):])
    k1 = DAYS.index("2023-07-28")
    ccc = (DAYS[:k1 + 1] + ccc_new[0], [0.08] * (k1 + 1) + ccc_new[1])
    book = {"F1": {"AAA": (60, aaa), "DDD": (40, ddd)}, "F2": {"BBB": (50, bbb), "DDD": (50, ddd)},
            "F3": {"AAA": (50, aaa), "EEE": (50, eee)}, "F4": {"AAA": (30, aaa), "CCC": (70, ccc)}}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        D = root / "funds"
        (D / "13f").mkdir(parents=True)
        (D / "prices").mkdir()
        with (D / "candidates.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["name", "cik", "manager", "type", "scope", "style"])
            for i, name in enumerate(book, 1):
                w.writerow([name, str(i), "", "", "", ""])
        for i, (name, hold) in enumerate(book.items(), 1):
            p = D / "13f" / f"{i:010d}"
            p.mkdir()
            lst = []
            for q in qs:
                filed = (date.fromisoformat(q) + timedelta(days=45)).isoformat()
                rows = []
                for cu, (dollars, (ds, cs)) in hold.items():
                    price = px_on(ds, cs, q)
                    rows.append([cu, cu + " INC", "COM", dollars * 1e7, dollars * 1e7 / price])
                (p / f"{q}.json").write_text(json.dumps({"period": q, "filed": filed, "accession": q, "rows": rows}))
                lst.append([q, filed, q, []])
            (p / "_list.json").write_text(json.dumps(lst))
        for t, (ds, cs) in (("AAA", aaa), ("BBB", bbb), ("CCC", ccc)):
            with (D / "prices" / f"{t}.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["date", "close"])
                w.writerows(zip(ds, cs))
        (D / "prices_state.json").write_text(json.dumps({t: "2026-12-07" for t in ("AAA", "BBB", "CCC")}))
        figi = {t: {"t": t, "n": t + " INC", "k": "Common Stock", "v": 2} for t in ("AAA", "BBB", "CCC")}
        (D / "figi.json").write_text(json.dumps(figi))
        saved = {k: getattr(F, k) for k in ("DATA", "D0", "D", "CAND", "F13", "FIGI", "PX", "SECT", "LATEST", "TDB", "STATE", "OUT", "closes", "MIN_VAL", "LAST_Q", "PEER_MIN_N", "PEER_MAX_W")}
        F.PEER_MIN_N, F.PEER_MAX_W = 1, 1.0                           # two-position test funds: peer rules tested elsewhere
        F.DATA, F.D0, F.D = root, D, D
        F.CAND, F.F13, F.FIGI, F.PX = D / "candidates.csv", D / "13f", D / "figi.json", D / "prices"
        F.SECT, F.LATEST, F.TDB, F.STATE, F.OUT = D / "sec.json", D / "latest.json", D / "td.json", D / "state.json", D / "funds.json"
        F.closes = lambda key: {"SPY": spy, "XBI": xbi}.get(key, ([], []))
        F.MIN_VAL = 1e6
        try:
            reset()
            F._PST = None                                             # read the state file written above
            F.build()
            out = json.loads(F.OUT.read_text())
        finally:
            for k, v in saved.items():
                setattr(F, k, v)
            reset()
    assert out["last_q"] == "2026-09-30" and out["rule"]["min_cov"] == F.MIN_COV
    rows = {r["name"]: r for r in out["funds"] + out["others"]}
    full = {f["name"]: f for f in out["funds"]}
    # F1: fully priced, 40% of it from the filings; its 5-year figure is the weighted mix of the two true paths
    q5 = qs[-21:]                                                     # 21 quarter ends = 20 quarters
    exp = 1.0
    for a, b in zip(q5, q5[1:]):
        exp *= 1 + 0.6 * (px_on(*aaa, b) / px_on(*aaa, a) - 1) + 0.4 * (px_on(*ddd, b) / px_on(*ddd, a) - 1)
    assert near(rows["F1"]["a5"], exp ** 0.2 - 1, 1e-9), (rows["F1"]["a5"], exp ** 0.2 - 1)
    assert near(rows["F1"]["cov_min"], 1.0) and near(rows["F1"]["cov_fil"], 0.4, 1e-9) and rows["F1"]["ranked"]
    assert "F1" in full and "rank" not in full["F1"] and out["funds"][0]["name"] == "F1"   # order, not rank tags
    assert out["apart"] == [] and out["luck"]["funds"] == 4 and out["luck"]["ahead"] == 4
    # F3: half the book has one filer only -> unpriced -> listed, not ranked, named with the failing quarter
    assert near(rows["F3"]["cov_min"], 0.5, 1e-9) and not rows["F3"]["ranked"] and "F3" not in full
    # F4: the spliced ticker file gives no return across the hole (the old code gave 40 / 0.08), so 70% is unpriced there
    assert near(rows["F4"]["cov_min"], 0.3, 1e-9) and not rows["F4"]["ranked"] and "F4" not in full
    assert sorted(u["name"] for u in out["unranked"]) == ["F3", "F4"] and all(u["cov_min"] < F.MIN_COV for u in out["unranked"])
    assert sorted(full) == ["F1", "F2"]
    assert -0.2 < rows["F4"]["a5"] < 0.5                             # and no absurd figure comes out of it
    # after-filing: daily prices only (AAA = 60% of F1), from the first close after each filing day
    af = full["F1"]["after"]
    assert af and near(af["cov"], 0.6, 1e-9) and 44 <= af["lag"] <= 46
    i, j = DAYS.index(next(x for x in DAYS if x > af["from"])), DAYS.index(next(x for x in DAYS if x > af["to"]))
    yrs = (date.fromisoformat(af["to"]) - date.fromisoformat(af["from"])).days / 365.25
    assert near(af["af"], (aaa[1][j] / aaa[1][i]) ** (1 / yrs) - 1, 1e-9)
    assert near(af["bf"], (xbi[1][j] / xbi[1][i]) ** (1 / yrs) - 1, 1e-9)


def test_after_filing_ends_where_every_live_file_reaches():
    """Ticker files are refetched monthly: one fetched before the newest filing date must shorten the last period
    for every holding and the benchmark, not knock holdings out of it."""
    qs = quarters(22, "2021-03-31")                                   # .. 2026-06-30
    q5 = qs[-20:]
    aaa, bbb, spy = path(10, 0.001), path(20, 0.0005), path(100, 0.0003)
    cut = DAYS.index("2026-08-03")                                    # BBB's file was last fetched on 3 Aug
    h = {q: {"rows": [["CA", "AAA", "COM", 600.0, 60.0], ["CB", "BBB", "COM", 400.0, 20.0]]} for q in qs}
    fg = {"CA": {"t": "AAA", "v": 2}, "CB": {"t": "BBB", "v": 2}}
    with tempfile.TemporaryDirectory() as tmp:
        old = F.F13
        F.F13 = Path(tmp)
        (F.F13 / "1").mkdir()
        lst = [[q, (date.fromisoformat(q) + timedelta(days=45)).isoformat(), q, []] for q in qs]
        (F.F13 / "1" / "_list.json").write_text(json.dumps(lst))
        try:
            reset({"T:AAA": aaa, "T:BBB": (bbb[0][:cut + 1], bbb[1][:cut + 1]), "SPY": spy},
                  {"AAA": "2026-12-07", "BBB": "2026-08-03"}, ({}, {}, {}))
            af = F.after_filing("1", h, fg, q5, "SPY")
        finally:
            F.F13 = old
    assert af["to"] == "2026-08-02" and near(af["cov"], 1.0)          # last filing 14 Aug: period cut to BBB's last day
    # a position disclosed late was not public on the filing date: the follower's basket is the 13F as filed
    h2 = {q: {"rows": h[q]["rows"] + [["CL", "LATE", "COM", 1000.0, 10.0]], "rows0": h[q]["rows"]} for q in qs}
    with tempfile.TemporaryDirectory() as tmp:
        old = F.F13
        F.F13 = Path(tmp)
        (F.F13 / "1").mkdir()
        (F.F13 / "1" / "_list.json").write_text(json.dumps(lst))
        try:
            reset({"T:AAA": aaa, "T:BBB": (bbb[0][:cut + 1], bbb[1][:cut + 1]), "SPY": spy},
                  {"AAA": "2026-12-07", "BBB": "2026-08-03"}, ({}, {}, {}))
            af2 = F.after_filing("1", h2, fg, q5, "SPY")
        finally:
            F.F13 = old
    assert af2 == af, (af2, af)
    i = DAYS.index(next(x for x in DAYS if x > af["from"]))
    yrs = (date.fromisoformat(af["to"]) - date.fromisoformat(af["from"])).days / 365.25
    assert near(af["bf"], (spy[1][cut] / spy[1][i]) ** (1 / yrs) - 1, 1e-9)


def test_newest_quarter_waits_for_refetched_prices():
    spy = path(100, 0.0004, [x for x in DAYS if x <= "2026-10-05"])
    reset({"SPY": spy, "XBI": spy})
    old = (F.candidates, F.CFG)
    F.candidates = lambda: []
    try:
        F.CFG = dict(F.CFG, key="T:XME")
        F._PST = {"XME": "2026-09-20"}                               # benchmark file not refetched since the quarter end
        assert F.last_quarter({}, today="2026-10-06") == "2026-06-30"
        F._PST = {"XME": "2026-10-03"}
        assert F.last_quarter({}, today="2026-10-06") == "2026-09-30"
        F._PST = {"XME": "2026-09-20"}                               # still not refetched 25 days on: stop waiting
        assert F.last_quarter({}, today="2026-10-26") == "2026-09-30"
    finally:
        F.candidates, F.CFG = old
        reset()


# ------------------------------------------------------------------------------------------------ price download
def test_price_step_ends_when_calls_fail():
    """A refused or failed vendor call is no verdict on the ticker (no 'none' mark, the stored file stays). Out of
    credits ends the step at once; other failures end it after three in a row. On 2026-12-09 a run retried every
    due ticker for over two hours once the day's credits were gone."""
    import urllib.error
    ok = {"status": "ok", "values": [{"datetime": "2026-12-04", "close": "10"}, {"datetime": "2026-12-07", "close": "11"}]}
    limit = {"code": 429, "message": "You have run out of API credits for the day.", "status": "error"}
    gone = {"code": 404, "message": "**symbol** not found", "status": "error"}
    down = {"code": 500, "status": "error"}
    http429 = urllib.error.HTTPError("u", 429, "Too Many Requests", None, None)
    today = date.today().isoformat()
    old = (F.get, F.needed_tickers, F.TD, F.MK, F.PX, F.D0, F.TDB, F.state)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def run(answers, budget=50, pst=None):
            calls = []

            def fake(url, tries=5, **kw):
                assert tries == 1, tries                              # no silent retries inside the download helper
                t = url.split("symbol=")[1].split("&")[0]
                calls.append(t)
                if isinstance(answers[t], Exception):
                    raise answers[t]
                return answers[t]
            F.get, F.needed_tickers, F.TD, F.MK = fake, (lambda: list(answers)), "k", ""
            F.PX, F.D0, F.TDB, F.state = root / "px", root, root / "td.json", (lambda: {})
            (root / "td.json").unlink(missing_ok=True)
            (root / "prices_state.json").write_text(json.dumps(pst or {}))
            with contextlib.redirect_stdout(io.StringIO()):
                F.prices(budget)
            used = json.loads((root / "td.json").read_text())[today] if (root / "td.json").exists() else 0
            return calls, json.loads((root / "prices_state.json").read_text()), used
        try:
            names = [f"T{i}" for i in range(10)]
            (root / "px").mkdir(exist_ok=True)
            (root / "px" / "T0.csv").write_text("date,close\n2021-01-04,5\n")
            # out of credits, as an HTTP refusal or as an answer: one call, nothing recorded, nothing counted;
            # a ticker that has a file keeps it and stays due
            for refusal in (http429, limit, {"code": 429, "status": "error"},
                            {"message": "You have run out of API credits for the current minute.", "status": "error"}):
                calls, pst, used = run({t: refusal for t in names}, pst={"T0": "2021-01-05"})
                assert calls == names[:1] and pst == {"T0": "2021-01-05"} and used == 0, (refusal, calls, pst, used)
                assert (root / "px" / "T0.csv").read_text() == "date,close\n2021-01-04,5\n"
            # outage or a broken answer: three tickers tried, nothing recorded
            for bad in (OSError("timed out"), urllib.error.HTTPError("u", 503, "Service Unavailable", None, None),
                        down, {"code": 401, "status": "error"}, ["not", "a", "dict"]):
                calls, pst, used = run({t: bad for t in names})
                assert calls == names[:3] and pst == {} and used == 0, (bad, calls, pst, used)
            # mixed: an answer (prices or "not found") resets the count; only "not found" is recorded as none;
            # the first refusal for lack of credits ends the step
            ans = dict(zip(names, [ok, gone, down, ok, down, down, ok, limit, ok, ok]))
            calls, pst, used = run(ans)
            assert calls == names[:8] and used == 4, (calls, used)
            assert pst == {"T0": today, "T1": "none:" + today, "T3": today, "T6": today}, pst
            assert (root / "px" / "T3.csv").read_text().splitlines() == ["date,close", "2026-12-04,10", "2026-12-07,11"]
            # the budget still ends the step, and a fresh or recently missing ticker is not asked again
            calls, pst, used = run({t: ok for t in names}, budget=2)
            assert calls == names[:2] and used == 2
            calls, pst, used = run({t: ok for t in names}, pst={"T0": today, "T1": "none:" + today})
            assert calls == names[2:] and used == 8
        finally:
            F.get, F.needed_tickers, F.TD, F.MK, F.PX, F.D0, F.TDB, F.state = old



# ------------------------------------------------------------------------------------------------ review fixes 2026-12-24
def test_luck_odds():
    """The luck odds match a plain simulation of 20 quarters of no-skill returns, and behave as they should."""
    import random
    rnd = random.Random(7)

    def plain(sd, gap, n=20000):
        ok = 0
        for _ in range(n):
            e = [rnd.gauss(0, sd) for _ in range(20)]
            blocks = [sum(e[4 * i:4 * i + 4]) for i in range(5)]
            ok += sum(e) > max(0.0, gap) and sum(b > 0 for b in blocks) >= 3
        return ok / n
    sect = [0.01 * ((-1) ** k) + 0.005 for k in range(20)]
    for sd, gap in ((0.05, 0.0), (0.08, 0.15), (0.15, 0.40)):
        spy = [(1 + x) * math.exp(gap / 20) - 1 for x in sect]          # SPY ahead of the sector fund by gap (logs)
        fund = [(1 + x) * math.exp(sd * (1 if k % 2 else -1)) - 1 for k, x in enumerate(sect)]   # swings of size sd
        odds, te = F.luck(fund, sect, spy)
        want = plain(sd * math.sqrt(20 / 19), gap)                       # the sample sd of +-sd over 20 quarters
        assert abs(odds - want) < 0.015, (sd, gap, odds, want)
        assert near(te, 2 * sd * math.sqrt(20 / 19), 1e-9)
    # sector fund level with SPY: about 41% whatever the swings; behind SPY: wider swings pass more often
    assert 0.39 < F.luck([0.1, -0.1] * 10, [0.0] * 20, [0.0] * 20)[0] < 0.43
    lo = F.luck([0.05, -0.05] * 10, [0.0] * 20, [0.02] * 20)[0]
    hi = F.luck([0.20, -0.20] * 10, [0.0] * 20, [0.02] * 20)[0]
    assert lo < hi < 0.41
    assert F.luck([0.01] * 20, [0.01] * 20, [0.0] * 20) == (None, 0.0)   # no swing at all: nothing to say


def test_peer_rules():
    q5 = quarters(21, "2020-12-31")[1:]
    def h_of(rows):
        return {F.prevq(b): {"rows": rows} for b in q5}
    spread = [[f"C{i}", f"CO{i}", "COM", 100.0, 10.0] for i in range(10)]
    fg = {"E1": {"k": "Mutual Fund"}, "G1": {"k": "Mutual Fund"}}
    st, why = F.peer(h_of(spread), fg, q5)
    assert why == [] and st["n"] == 10 and near(st["largest"], 0.1)
    few = spread[:5]
    assert F.peer(h_of(few), fg, q5)[1] == ["5 positions"]
    big = spread[:9] + [["C9", "CO9", "COM", 1000.0, 10.0]]           # 1000 of 1900 = 53% of the top 20
    assert F.peer(h_of(big), fg, q5)[1] == ["one position is 53% of the top 20"]
    etf = spread + [["E1", "ISHARES HIGH YIELD", "ETF", 300.0, 10.0]]  # 300 of 1300 = 23% in funds
    assert F.peer(h_of(etf), fg, q5)[1] == ["23% of the 13F in funds and ETFs"]
    gold = spread + [["G1", "SPROTT PHYSICAL GOLD TRUST", "UNIT", 300.0, 10.0]]
    old = F.BOOK
    try:
        assert F.peer(h_of(gold), fg, q5)[1] == ["23% of the 13F in funds and ETFs"]
        F.BOOK = "resources"                                          # a gold trust is a holding in the mining book
        assert F.peer(h_of(gold), fg, q5)[1] == []
    finally:
        F.BOOK = old


def test_late_disclosed_rows():
    """A NEW HOLDINGS amendment adds positions to the period (what the fund held), not to what was public on the
    filing date; a CUSIP already in the 13F is not counted twice."""
    with tempfile.TemporaryDirectory() as tmp:
        old = F.F13
        F.F13 = Path(tmp)
        (F.F13 / "1").mkdir()
        (F.F13 / "1" / "2026-06-30.json").write_text(json.dumps({"period": "2026-06-30", "filed": "2026-08-14", "accession": "a",
            "rows": [["CA", "AAA", "COM", 600.0, 60.0], ["CB", "BBB", "COM", 400.0, 20.0], ["CC", "CCC", "COM", 50.0, 5.0]],
            "late": [{"filed": "2026-11-20", "accession": "b", "rows": [["CL", "LATE", "COM", 500.0, 10.0], ["CA", "AAA", "COM", 600.0, 60.0]]}]}))
        try:
            h = F.holdings("1")
        finally:
            F.F13 = old
    j = h["2026-06-30"]
    assert [r[0] for r in j["rows0"]] == ["CA", "CB", "CC"] and [r[0] for r in j["rows"]] == ["CA", "CB", "CC", "CL"]
    assert j["late"] == {"CL": "2026-11-20"}


def test_collect_reads_new_holdings_amendments():
    """collect(): a NEW HOLDINGS amendment is stored as late rows; a later RESTATEMENT replaces everything before it;
    nothing is fetched twice."""
    q = "2026-06-30"
    table = lambda rows: ("<informationTable>" + "".join(
        f"<infoTable><nameOfIssuer>{n}</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>{c}</cusip><value>{v}</value>"
        f"<shrsOrPrnAmt><sshPrnamt>{sh}</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt></infoTable>"
        for c, n, v, sh in rows) + "</informationTable>").encode()
    docs = {"orig": table([("CA", "AAA", 600, 60)]), "new1": table([("CL", "LATE", 500, 10)]),
            "rest": table([("CA", "AAA", 600, 60), ("CL", "LATE", 500, 10), ("CR", "RRR", 70, 7)])}
    kinds = {"new1": "NEW HOLDINGS", "rest": "RESTATEMENT"}
    filings = [("13F-HR", "2026-08-14", q, "orig"), ("13F-HR/A", "2026-11-20", q, "new1")]
    calls = []

    def fake_get(url, raw=False, **kw):
        calls.append(url)
        if "submissions" in url:
            return {"filings": {"recent": {"form": [f[0] for f in filings], "filingDate": [f[1] for f in filings],
                                           "reportDate": [f[2] for f in filings], "accessionNumber": [f[3] for f in filings]}}}
        acc = url.split("/")[-2]
        if url.endswith("primary_doc.xml"):
            return f"<amendmentType>{kinds.get(acc, '')}</amendmentType>".encode()
        if url.endswith("index.json"):
            return {"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "table.xml"}]}}
        return docs[acc]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        saved = {k: getattr(F, k) for k in ("get", "F13", "STATE", "CAND", "figi")}
        F.get, F.F13, F.STATE, F.CAND = fake_get, root / "13f", root / "state.json", root / "cand.csv"
        F.figi = lambda t_end: None
        F.CAND.write_text("name,cik\nFUND,1\n")
        try:
            F.collect(5)
            j = json.loads((F.F13 / "0000000001" / f"{q}.json").read_text())
            assert j["accession"] == "orig" and [x["accession"] for x in j["late"]] == ["new1"]
            assert j["late"][0]["rows"][0][0] == "CL" and j["late"][0]["filed"] == "2026-11-20"
            n = len(calls)
            st = json.loads(F.STATE.read_text())
            st["lists"]["0000000001"] = "2000-01-01"                  # list read again, nothing else fetched
            F.STATE.write_text(json.dumps(st))
            F.collect(5)
            assert not any(u.endswith(("table.xml", "index.json")) for u in calls[n:]), calls[n:]
            filings.append(("13F-HR/A", "2026-12-01", q, "rest"))       # a restatement replaces original and late rows
            st = json.loads(F.STATE.read_text())
            st["lists"]["0000000001"] = "2000-01-01"
            F.STATE.write_text(json.dumps(st))
            F.collect(5)
            j = json.loads((F.F13 / "0000000001" / f"{q}.json").read_text())
            assert j["accession"] == "rest" and "late" not in j and len(j["rows"]) == 3
        finally:
            for k, v in saved.items():
                setattr(F, k, v)


def test_figi_second_lookup_on_every_us_venue():
    """A top-20 CUSIP the composite code and the old retry left without a ticker is asked once more without an
    exchange; a single-venue US listing (Frontier: UB, UX) is taken, a foreign one is not, and it is not asked again."""
    bodies = []

    class Resp:
        def __init__(self, data):
            self.data = data
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps(self.data).encode()

    def fake_urlopen(req, timeout=60):
        body = json.loads(req.data)
        bodies.append(body)
        out = []
        for b in body:
            if b["idValue"] == "35909D109":
                out.append({"data": [{"exchCode": "GR", "ticker": "FTR1", "name": "FRONTIER (GERMANY)"},
                                     {"exchCode": "UX", "ticker": "FYBR", "name": "FRONTIER COMMUNICATIONS"},
                                     {"exchCode": "UB", "ticker": "FYBR", "name": "FRONTIER COMMUNICATIONS"}]})
            else:
                out.append({"data": [{"exchCode": "GR", "ticker": "XX", "name": "ONLY ABROAD"}]})
        return Resp(out)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        saved = {k: getattr(F, k) for k in ("F13", "FIGI", "SECT", "sec_tickers")}
        F.F13, F.FIGI, F.SECT = root / "13f", root / "figi.json", root / "sec.json"
        F.sec_tickers = lambda: None
        (F.F13 / "1").mkdir(parents=True)
        (F.F13 / "1" / "2026-06-30.json").write_text(json.dumps({"period": "2026-06-30", "rows": [
            ["35909D109", "FRONTIER", "COM", 900.0, 30.0], ["99999X109", "ABROAD", "COM", 800.0, 30.0],
            ["11111A101", "OLD", "COM", 1.0, 1.0]]}))
        F.FIGI.write_text(json.dumps({"35909D109": {"t": "", "v": 3}, "99999X109": {"t": "", "v": 3},
                                      "11111A101": {"t": "OLD", "v": 2}}))
        old_open, old_sleep = F.urllib.request.urlopen, F.time.sleep
        F.urllib.request.urlopen, F.time.sleep = fake_urlopen, (lambda s: None)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                F.figi(F.time.time() + 60)
                have = json.loads(F.FIGI.read_text())
                F.figi(F.time.time() + 60)
        finally:
            F.urllib.request.urlopen, F.time.sleep = old_open, old_sleep
            for k, v in saved.items():
                setattr(F, k, v)
    assert len(bodies) == 1 and sorted(b["idValue"] for b in bodies[0]) == ["35909D109", "99999X109"]
    assert all("exchCode" not in b for b in bodies[0])                # every venue, not the composite only
    assert have["35909D109"]["t"] == "FYBR" and have["35909D109"]["x"] == 1
    assert have["99999X109"]["t"] == "" and have["99999X109"]["x"] == 1 and have["11111A101"]["t"] == "OLD"


def test_check_out():
    good = {"ranked": True, "bench": {"SPY": {"blocks": [0.1] * 5}}, "funds": [
        {"name": "A", "ranked": True, "peer_ok": True, "ahead": True, "a5": 0.2, "quarters": [["2026-09-30", 0.1, 0.1, 1.0]]}]}
    assert F.check_out(good) == []
    bad = json.loads(json.dumps(good))
    bad["funds"][0]["quarters"][0][1] = 48.0                         # Glendon's +4,804% quarter
    assert any("price error" in b for b in F.check_out(bad))
    bad = json.loads(json.dumps(good))
    bad["funds"][0]["peer_ok"] = False
    assert any("does not pass" in b for bad_ in [bad] for b in F.check_out(bad_))
    bad = json.loads(json.dumps(good))
    bad["funds"][0]["a5"] = float("nan")
    assert F.check_out(bad)
    hold = {"ranked": False, "bench": {"SPY": {"blocks": [0.1] * 5}}, "funds": [{"name": "S"}]}
    assert F.check_out(hold) == []                                   # the holdings page has no returns to check


def test_shares_out_and_offered():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "shares").mkdir()
        (root / "raises").mkdir()
        (root / "shares" / "7.json").write_text(json.dumps({"rows": [["2025-12-31", "2026-02-10", 50e6],
            ["2026-06-30", "2026-08-10", 60e6], ["2026-10-31", "2026-11-10", 80e6], ["2027-06-30", "2027-08-10", 90e6]]}))
        (root / "raises" / "7.json").write_text(json.dumps({"raises": [
            {"type": "atm", "filed": "2026-08-01"}, {"type": "priced", "filed": "2026-08-07", "price": 16.0},
            {"type": "priced", "filed": "2026-10-02", "price": 20.0}]}))
        old = F.DATA
        F.DATA = root
        try:
            reset()
            assert F.shares_out("7", "2026-09-30") == 80e6            # the next 10-Q's cover page is nearest
            assert F.shares_out("7", "2026-03-31") == 50e6
            assert F.shares_out("7", "2024-12-31") is None            # nothing within the window
            assert F.shares_out("T:X", "2026-09-30") is None
            assert F.offered("7", "2026-06-30", "2026-09-30") == {"price": 16.0, "filed": "2026-08-07"}
            assert F.offered("7", "2025-06-30", "2025-09-30") is None and F.offered("T:X", "2026-06-30", "2026-09-30") is None
        finally:
            F.DATA = old
            reset()


def _book(root, book, funds, prices, figi=None, closes=None, cand=None):
    """Write a small book (candidates, 13F files, price files) under root and build it. funds = {name: {quarter:
    {"rows": [[cusip, name, title, value, shares]], "late": [...]}}}; prices = {ticker: (days, closes)}."""
    D = root / "funds"
    (D / "13f").mkdir(parents=True)
    (D / "prices").mkdir()
    with (D / "candidates.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "cik", "manager", "type", "scope", "style"])
        for i, name in enumerate(funds, 1):
            w.writerow([name, str(i), "", (cand or {}).get(name, ""), "", ""])
    for i, (name, per) in enumerate(funds.items(), 1):
        p = D / "13f" / f"{i:010d}"
        p.mkdir()
        lst = []
        for q, j in per.items():
            filed = (date.fromisoformat(q) + timedelta(days=45)).isoformat()
            (p / f"{q}.json").write_text(json.dumps({"period": q, "filed": filed, "accession": q, **j}))
            lst.append([q, filed, q, []])
        (p / "_list.json").write_text(json.dumps(lst))
    for t, (ds, cs) in prices.items():
        with (D / "prices" / f"{t}.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["date", "close"])
            w.writerows(zip(ds, cs))
    (D / "prices_state.json").write_text(json.dumps({t: "2026-12-07" for t in prices}))
    fg = {t: {"t": t, "n": t + " INC", "k": "Common Stock", "v": 2} for t in prices}
    fg.update(figi or {})
    (D / "figi.json").write_text(json.dumps(fg))
    keys = ("DATA", "D0", "D", "CAND", "F13", "FIGI", "PX", "SECT", "LATEST", "TDB", "STATE", "OUT", "closes", "MIN_VAL",
            "LAST_Q", "BOOK", "CFG")
    saved = {k: getattr(F, k) for k in keys}
    F.DATA, F.D0, F.D, F.BOOK, F.CFG = root, D, D, book, F.BOOKS[book]
    F.CAND, F.F13, F.FIGI, F.PX = D / "candidates.csv", D / "13f", D / "figi.json", D / "prices"
    F.SECT, F.LATEST, F.TDB, F.STATE, F.OUT = D / "sec.json", D / "latest.json", D / "td.json", D / "state.json", D / "funds.json"
    F.closes = lambda key: (closes or {}).get(key, ([], []))
    F.MIN_VAL = 1e6
    try:
        reset()
        F._PST = None
        with contextlib.redirect_stdout(io.StringIO()):
            F.build()
        return json.loads(F.OUT.read_text())
    finally:
        for k, v in saved.items():
            setattr(F, k, v)
        reset()


def test_build_conviction_buys_and_sales():
    """The buy and sale tables count shares bought or sold as a share of the book, not weights moved by price, leave
    funds and ETFs out, and flag positions disclosed late."""
    qs = quarters(24, "2020-12-31")
    last, prev = qs[-1], qs[-2]
    px = {f"P{i}": path(10 + i, 0.0012 if i != 1 else 0.0012) for i in range(10)}
    k = DAYS.index("2026-08-03")                                      # P1 doubles in the last quarter: weight up, no buying
    px["P1"] = (px["P1"][0], px["P1"][1][:k] + [c * 2 for c in px["P1"][1][k:]])
    spy, xbi = path(100, 0.0004), path(100, 0.0001)
    def row(t, sh, q):
        return [t, t + " INC", "COM", sh * px_on(*px[t], q), sh]
    per = {}
    for q in qs:
        rows = [row(f"P{i}", 1000.0, q) for i in range(10)]
        if q == last:
            rows = [row("P0", 1500.0, q)] + [row(f"P{i}", 1000.0, q) for i in range(1, 8)] + [row("P8", 700.0, q)]   # P9 sold out
        per[q] = {"rows": rows}
    tot_rows = sum(r[3] for r in per[last]["rows"])
    # new positions without a price file (13F price only): NEWA at 3% of the book, NEWB at 1%; an ETF at 5%; a late one at 2.5%
    tot = tot_rows / (1 - 0.03 - 0.01 - 0.05 - 0.025)
    per[last]["rows"] += [["NEWA", "NEW A INC", "COM", 0.03 * tot, 100.0], ["NEWB", "NEW B INC", "COM", 0.01 * tot, 100.0],
                          ["ETF1", "ISHARES BIG ETF", "ETF", 0.05 * tot, 100.0]]
    per[last]["late"] = [{"filed": "2026-12-01", "accession": "L1", "rows": [["LATEA", "LATE A INC", "COM", 0.025 * tot, 100.0]]}]
    with tempfile.TemporaryDirectory() as tmp:
        out = _book(Path(tmp), "biotech", {"G1": per}, px, figi={"ETF1": {"t": "", "k": "Mutual Fund", "v": 2}},
                    closes={"SPY": spy, "XBI": xbi})
    assert [f["name"] for f in out["funds"]] == ["G1"] and out["funds"][0]["peer_ok"]
    tot_b = out["funds"][0]["pf"]["value"]
    assert near(tot_b, tot, 1e-6 * tot)
    buys = {a["n"]: a for a in out["buys"]}
    assert sorted(buys) == ["LATE A INC", "NEW A INC", "P0 INC"], sorted(buys)    # not NEWB (1%), P1 (price), ETF1 (fund)
    assert near(buys["NEW A INC"]["pts"], 0.03, 1e-9) and near(buys["LATE A INC"]["pts"], 0.025, 1e-9)
    assert buys["LATE A INC"]["by"][0]["late"] == "2026-12-01" and buys["NEW A INC"]["by"][0]["late"] is None
    assert near(buys["P0 INC"]["pts"], 500 * px_on(*px["P0"], last) / tot, 1e-6)
    assert [a["pts"] for a in out["buys"]] == sorted((a["pts"] for a in out["buys"]), reverse=True)   # ordered by share bought
    sells = {a["n"]: a for a in out["sells"]}
    assert sorted(sells) == ["P8 INC", "P9 INC"], sorted(sells)
    w9 = per[prev]["rows"][9][3] / sum(r[3] for r in per[prev]["rows"])   # P9's weight in the previous 13F
    assert sells["P9 INC"]["by"][0]["a"] == "exit" and near(sells["P9 INC"]["pts"], w9, 1e-9)
    assert sells["P8 INC"]["by"][0]["a"] == "cut" and near(sells["P8 INC"]["pts"], 300 * px_on(*px["P8"], last) / tot, 1e-6)
    assert out["funds"][0]["luck"] is not None and "rank" not in out["funds"][0]


def test_build_peer_rules_and_special_tab():
    qs = quarters(24, "2020-12-31")
    px = {f"P{i}": path(10 + i, 0.0012) for i in range(10)}
    spy, xbi, iwm = path(100, 0.0004), path(100, 0.0001), path(100, 0.0002)
    def book(weights):
        return {q: {"rows": [[f"P{i}", f"P{i} INC", "COM", w * 1e8, w * 1e8 / px_on(*px[f"P{i}"], q)]
                             for i, w in enumerate(weights)]} for q in qs}
    funds = {"SPREAD": book([1.0] * 10), "ONE": book([9.0] + [1.0] * 9), "FEW": book([1.0] * 5), "BIG": book([3.0] * 10)}
    with tempfile.TemporaryDirectory() as tmp:
        out = _book(Path(tmp), "biotech", funds, px, closes={"SPY": spy, "XBI": xbi})
    assert sorted(f["name"] for f in out["funds"]) == ["BIG", "SPREAD"]
    assert {a["name"]: a["why"] for a in out["apart"]} == {"ONE": "one position is 50% of the top 20", "FEW": "5 positions"}
    # Special situations: listed by 13F value, no returns, no ranking filter, same buy and sale tables
    px["IWM"] = iwm
    with tempfile.TemporaryDirectory() as tmp:
        out = _book(Path(tmp), "special", funds, px, closes={"SPY": spy})
    assert out["ranked"] is False and out["luck"] is None and out["apart"] == []
    assert [f["name"] for f in out["funds"]] == ["BIG", "ONE", "SPREAD", "FEW"]
    assert all("a5" not in f and "quarters" not in f for f in out["funds"])


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok", t.__name__)
    print("ALL TESTS PASSED (%d)" % len(tests))
