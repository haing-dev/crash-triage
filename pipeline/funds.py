"""
Top biotech investors: 13F records, current portfolios and this quarter's accumulation (owner-only page).

Public data only (SEC 13F filings, public prices). WRDS chose the candidate funds and checked the method
(stock-screener docs/research/equity/BIOTECH_HF_LEADERBOARD_REGISTRATION.md); no WRDS number is stored here.

Method (hedgefollow.com's "manager-weighted" return, START weights, as verified against the site on 2026-11-19):
  each quarter q, the fund's 20 largest 13F stock positions by reported value at the end of quarter q-1 (options
  left out), each one's price return from the last close on or before the end of q-1 to the last close on or before
  the end of q (a stock that stopped trading: its last close), value-weighted (MW) and equal-weighted (EW);
  quarters chained. 5 years = the last 20 quarters with a result, 3 years = the last 12.
Consistent = 5-year annualised MW above XBI and above SPY over the same quarters AND ahead of XBI in at least 3 of
  the 5 four-quarter blocks. The page shows the 20 consistent funds with the highest 5-year MW return.
Estimated average cost (break-even) of a position: shares added in a quarter are taken as bought at that
  quarter-end's 13F price (reported value / shares); sales leave the cost unchanged; a share-count jump that the
  13F price offsets (split or reverse split) re-bases the position. P&L = latest close / average cost - 1.
Accumulation: per stock, among the 20 funds, how many opened or added in the latest 13F quarter, the dollars added
  (change in shares x that quarter-end price) and the move since the quarter end. "Not run up yet" = latest close at
  most 20% above the quarter-end price.

Steps (each resumable, caches under data/funds/):
  python funds.py collect [--minutes N]   13F filings of every candidate (SEC), CUSIP -> ticker (OpenFIGI)
  python funds.py prices  [--td N]        daily closes for securities outside the biotech universe (Twelve Data),
                                          latest close of every listed US stock (Massive grouped daily)
  python funds.py build                   returns, ranking, portfolios, accumulation -> data/funds/funds.json
"""
import argparse, csv, json, math, os, re, statistics, sys, time, urllib.request
import xml.etree.ElementTree as ET
from bisect import bisect_right
from datetime import date, timedelta

from common import DATA, closes, get, universe

D = DATA / "funds"
CAND = D / "candidates.csv"
F13 = D / "13f"
FIGI = D / "figi.json"
PX = D / "prices"
SECT = D / "sec_tickers.json"            # SEC company_tickers_exchange.json (public): name -> ticker fallback
STATE = D / "state.json"
OUT = D / "funds.json"
HIST_FROM = "2013-06-30"                  # 13F information tables are XML from mid-2013
WINDOW_FROM = "2020-12-31"                # first weights of the 5-year window (+ spare quarters)
TOP, YEARS5, YEARS3, BLOCKS, MIN_BLOCKS, RUNUP, SHOW, MIN_VAL = 20, 20, 12, 5, 3, 0.20, 20, 5e8
CONC_TOP, CONC_MIN = 5, 0.025            # concentrated positions: each fund's 5 largest, above 2.5% of its portfolio
TD_DAY = 350                             # Twelve Data calls a day for this page across all runs (screener uses ~240 of 800)
TD = os.environ.get("TWELVEDATA_API_KEY", "")
MK = os.environ.get("MASSIVE_API_KEY", "")
FIGI_KEY = os.environ.get("OPENFIGI_API_KEY", "")
DOLLARS_FROM = "2023-01-03"
US_EXCH = {"US", "UN", "UW", "UQ", "UA", "UR", "UP", "UV", "UF"}               # 13F values are in $ thousands before this filing date, whole $ after


def qends(a, b):
    out, y, m = [], int(a[:4]), int(a[5:7])
    while True:
        d = date(y, m, 1) + timedelta(days=32)
        d = date(d.year, d.month, 1) - timedelta(days=1)
        if d.isoformat() > b:
            return out
        if d.isoformat() >= a:
            out.append(d.isoformat())
        y, m = (y + 1, m - 9) if m > 9 else (y, m + 3)


def nextq(a):
    return qends(a, (date.fromisoformat(a) + timedelta(days=100)).isoformat())[1]


def prevq(b):
    return qends((date.fromisoformat(b) - timedelta(days=100)).isoformat(), b)[-2]


def candidates():
    return [r for r in csv.DictReader(CAND.open())] if CAND.exists() else []


def state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(st):
    STATE.write_text(json.dumps(st, indent=1, sort_keys=True))


# ------------------------------------------------------------------------------------------- collect (SEC + FIGI)
def thirteenf_list(cik):
    """Original 13F-HR filings: [(period, filed, accession)], one per period (the first filed)."""
    s = get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json") or {}
    pages = [s.get("filings", {}).get("recent", {})]
    pages += [get(f"https://data.sec.gov/submissions/{fl['name']}") or {} for fl in s.get("filings", {}).get("files", [])]
    seen = {}
    for p in pages:
        for form, fd, rd, acc in zip(p.get("form", []), p.get("filingDate", []), p.get("reportDate", []),
                                     p.get("accessionNumber", [])):
            if form == "13F-HR" and rd and (rd not in seen or fd < seen[rd][0]):
                seen[rd] = (fd, acc)
    return sorted((rd, fd, acc) for rd, (fd, acc) in seen.items())


def info_table(cik, acc):
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
    idx = get(base + "index.json") or {}
    xmls = [i["name"] for i in idx.get("directory", {}).get("item", []) if i["name"].lower().endswith(".xml")]
    xmls = [x for x in xmls if x.lower() != "primary_doc.xml"] or xmls
    for x in xmls:
        b = get(base + x, raw=True)
        if b and b"infoTable" in b:
            return b
    return None


def parse_table(b, filed):
    root = ET.fromstring(b)
    strip = lambda t: t.split("}")[-1]
    agg = {}
    mult = 1000.0 if filed < DOLLARS_FROM else 1.0
    for it in root.iter():
        if strip(it.tag) != "infoTable":
            continue
        f = {}
        for c in it.iter():
            f[strip(c.tag)] = (c.text or "").strip()
        if f.get("putCall") or f.get("sshPrnamtType", "SH").upper() != "SH":
            continue
        cu = f.get("cusip", "").upper()
        try:
            v, sh = float(f.get("value") or 0) * mult, float(f.get("sshPrnamt") or 0)
        except ValueError:
            continue
        if not cu or sh <= 0:
            continue
        a = agg.setdefault(cu, [cu, f.get("nameOfIssuer", ""), f.get("titleOfClass", ""), 0.0, 0.0])
        a[3] += v
        a[4] += sh
    return list(agg.values())


def collect(minutes, figi_minutes=15):
    t_end = time.time() + minutes * 60
    st = state()
    done = st.setdefault("lists", {})
    F13.mkdir(parents=True, exist_ok=True)
    final = set(st.get("final", []))
    for c in candidates():
        cik = c["cik"].zfill(10)
        if time.time() > t_end:
            break
        if done.get(cik, "") < date.today().isoformat():
            try:
                lst = thirteenf_list(cik)
            except Exception as e:  # noqa: BLE001
                print(cik, "list failed", str(e)[:120])
                continue
            (F13 / cik).mkdir(exist_ok=True)
            (F13 / cik / "_list.json").write_text(json.dumps(lst))
            done[cik] = date.today().isoformat()
            save_state(st)
        lst = json.loads((F13 / cik / "_list.json").read_text())
        start = HIST_FROM if cik in final else "2020-09-30"
        for rd, fd, acc in lst:
            p = F13 / cik / f"{rd}.json"
            if rd < start or p.exists() or time.time() > t_end:
                continue
            try:
                b = info_table(cik, acc)
                rows = parse_table(b, fd) if b else []
            except Exception as e:  # noqa: BLE001
                print(cik, rd, "failed", str(e)[:120])
                continue
            p.write_text(json.dumps({"period": rd, "filed": fd, "accession": acc, "rows": rows}, separators=(",", ":")))
            print(c["name"][:30], rd, len(rows), "positions")
    figi(time.time() + figi_minutes * 60)


def sec_tickers():
    """SEC's public company -> ticker list (exchange-listed only), refreshed once a day."""
    if SECT.exists() and date.fromtimestamp(SECT.stat().st_mtime) >= date.today():
        return
    try:
        j = get("https://www.sec.gov/files/company_tickers_exchange.json") or {}
    except Exception as e:  # noqa: BLE001
        print("sec tickers", str(e)[:120])
        return
    f = j.get("fields", [])
    rows = [dict(zip(f, r)) for r in j.get("data", [])]
    keep = [[r["name"], r["ticker"]] for r in rows if r.get("exchange") in ("Nasdaq", "NYSE", "NYSE American", "CBOE")]
    if keep:
        SECT.write_text(json.dumps(keep, separators=(",", ":")))
        print("SEC tickers:", len(keep))


def figi(t_end):
    sec_tickers()
    have = json.loads(FIGI.read_text()) if FIGI.exists() else {}
    need = set()
    for p in F13.glob("*/*.json"):
        if p.name.startswith("_"):
            continue
        for r in json.loads(p.read_text())["rows"]:
            f = have.get(r[0])
            if not f or f.get("v") not in (2, 3, 4) or (f.get("v") == 2 and not f.get("t")) \
                    or (f.get("v") == 3 and not f.get("t") and r[0][:1].isalpha()):
                need.add(r[0])
    need = sorted(need)
    print("CUSIPs to map:", len(need))
    gap = 0.25 if FIGI_KEY else 2.6
    size = 100 if FIGI_KEY else 10
    for i in range(0, len(need), size):
        if time.time() > t_end:
            break
        chunk = need[i:i + size]
        retry = [c for c in chunk if have.get(c, {}).get("v") == 2]       # US composite empty: any US exchange
        cins = [c for c in chunk if have.get(c, {}).get("v") == 3]        # foreign code (letter first): ID_CINS
        body = json.dumps([{"idType": "ID_CINS", "idValue": c} if c in cins else
                           dict({"idType": "ID_CUSIP", "idValue": c}, **({} if c in retry else {"exchCode": "US"}))
                           for c in chunk]).encode()
        h = {"Content-Type": "application/json"}
        if FIGI_KEY:
            h["X-OPENFIGI-APIKEY"] = FIGI_KEY
        try:
            with urllib.request.urlopen(urllib.request.Request("https://api.openfigi.com/v3/mapping", body, h), timeout=60) as r:
                res = json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            print("openfigi", str(e)[:120])
            time.sleep(20)
            continue
        for c, x in zip(chunk, res):
            data = [d for d in (x.get("data") or []) if d.get("exchCode") in US_EXCH]   # US listings only
            data.sort(key=lambda d: d.get("exchCode") != "US")
            d = data[0] if data else {}
            have[c] = {"t": d.get("ticker", ""), "n": d.get("name", ""), "k": d.get("securityType2") or d.get("securityType", ""),
                       "v": 4 if c in cins else (3 if c in retry else 2)}
        FIGI.write_text(json.dumps(have, separators=(",", ":"), sort_keys=True))
        time.sleep(gap)


# ------------------------------------------------------------------------------------------- securities and prices
_UNI = None


def uni_maps():
    global _UNI
    if _UNI is None:
        u = universe()
        by_t = {}
        for rank in (0, 1, 2):                  # listed companies' own tickers first, then others, then Tiingo names
            for cik, r in u.items():
                t = (r.get("tiingo_ticker") if rank == 2 else r.get("ticker")) or ""
                if t and (rank == 2 or (r.get("status") == "listed") == (rank == 0)):
                    by_t.setdefault(t.upper(), cik)
        codes = json.loads((DATA / "holdings" / "cusips.json").read_text())
        by6, n6 = {}, {}
        for cik, cs in codes.items():
            for c in cs:
                n6[c] = n6.get(c, 0) + 1
                by6[c] = cik
        by6 = {c: k for c, k in by6.items() if n6[c] == 1}
        _UNI = (u, by_t, by6)
    return _UNI


_SUFFIX = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC", "NV", "SA", "AG",
           "SE", "AB", "ASA", "AS", "LLC", "LP", "HOLDINGS", "HLDGS", "HOLDING", "GROUP", "THE", "ADR", "ADS", "SPONSORED",
           "SPON", "NEW", "DEL", "CL", "CLASS", "A", "ORD", "SHS", "COM", "BV", "HLDNG", "HLDG", "I", "AS", "AD"}


def norm_name(n):
    w = re.sub(r"[^A-Z0-9 ]", " ", (n or "").upper().replace("&", " AND ").replace("N.V.", "NV").replace("S.A.", "SA")).split()
    j = []
    for x in w:                                 # "N V" -> "NV", "A S" -> "AS"
        if len(x) == 1 and j and len(j[-1]) <= 2 and j[-1].isalpha() and x.isalpha():
            j[-1] += x
        else:
            j.append(x)
    w = [x for x in j if x != "THE"]
    while w and w[-1] in _SUFFIX:
        w.pop()
    s = " ".join(w)
    return s if len(s) >= 4 else ""


_NM = None


def name_maps():
    """Unique normalised name -> universe CIK, and -> SEC ticker (fallback when no CUSIP mapping exists)."""
    global _NM
    if _NM is None:
        u = uni_maps()[0]
        cnt, by_u = {}, {}
        for cik, r in u.items():
            k = norm_name(r.get("name"))
            if k:
                cnt[k] = cnt.get(k, 0) + 1
                by_u[k] = cik
        by_u = {k: v for k, v in by_u.items() if cnt[k] == 1}
        cnt, by_s = {}, {}
        for nm, t in (json.loads(SECT.read_text()) if SECT.exists() else []):
            k = norm_name(nm)
            if k and t:
                cnt.setdefault(k, set()).add(t.upper())
                by_s[k] = t.upper()
        by_s = {k: v for k, v in by_s.items() if len(cnt[k]) == 1}
        _NM = (by_u, by_s)
    return _NM


def security(cusip, fg, name=""):
    """(price key, ticker, name): price key = universe CIK, 'SPY'/'XBI', 'T:<ticker>' (data/funds/prices) or None.
    name = the 13F issuer name: used only when the CUSIP has no ticker mapping."""
    u, by_t, by6 = uni_maps()
    f = fg.get(cusip) or {}
    t = (f.get("t") or "").upper().replace("/", ".")
    if f.get("v") not in (2, 3, 4) and not re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", t):
        t = ""                                  # old mapping that picked a foreign listing
    if t in ("SPY", "XBI"):
        return t, t, f.get("n", t)
    cik = by_t.get(t) if t else None
    if not cik and cusip[:6] in by6:
        cik = by6[cusip[:6]]
    if not t and not cik and name:
        by_u, by_s = name_maps()
        k = norm_name(name)
        cik = by_u.get(k)
        if not cik:
            t = by_s.get(k, "")
    if cik and cik in u and (DATA / "prices" / f"{cik}.csv").exists():
        return cik, (u[cik].get("ticker") or t), (u[cik].get("name") or f.get("n", ""))
    if t:
        return "T:" + t, t, f.get("n", "")
    return None, "", f.get("n", "")


def series(key):
    if key is None:
        return [], []
    if key.startswith("T:"):
        p = PX / f"{key[2:]}.csv"
        if not p.exists():
            return [], []
        rows = [(r["date"], float(r["close"])) for r in csv.DictReader(p.open()) if r["close"]]
        return [d for d, _ in rows], [c for _, c in rows]
    return closes(key)


def close_on(key, d):
    ds, cs = series(key)
    i = bisect_right(ds, d) - 1
    return (cs[i], ds[i]) if i >= 0 else (None, None)


def units_fix(rows):
    """Some filers keep reporting values in $ thousands after the 2023 switch to whole dollars (or the reverse):
    a median implied price (value / shares) below $0.20 means thousands, above $2,000 means already multiplied."""
    px = sorted(r[3] / r[4] for r in rows if r[4] > 0 and r[3] > 0)
    if len(px) < 3:
        return rows
    m = px[len(px) // 2]
    k = 1000.0 if m < 0.2 else (0.001 if m > 2000 else 1.0)
    return rows if k == 1.0 else [[r[0], r[1], r[2], r[3] * k, r[4]] for r in rows]


def holdings(cik):
    out = {}
    for p in sorted((F13 / cik).glob("*.json")):
        if not p.name.startswith("_"):
            j = json.loads(p.read_text())
            j["rows"] = units_fix(j["rows"])
            out[j["period"]] = j
    return out


def top20(rows):
    return sorted(rows, key=lambda r: -r[3])[:TOP]


def needed_tickers():
    fg = json.loads(FIGI.read_text()) if FIGI.exists() else {}
    need = {}
    for c in candidates():
        cik = c["cik"].zfill(10)
        h = holdings(cik)
        ps = sorted(h)
        for q in ps:
            if q < WINDOW_FROM:
                continue
            for r in top20(h[q]["rows"]):
                k, t, _ = security(r[0], fg, r[1])
                if k and k.startswith("T:"):
                    need[t] = need.get(t, 0) + r[3]
    return sorted(need, key=lambda t: -need[t])


def prices(td_budget):
    PX.mkdir(parents=True, exist_ok=True)
    st = state()
    pst = st.setdefault("prices", {})
    today = date.today().isoformat()
    day = st.setdefault("td_used", {})
    for k in [k for k in day if k != today]:
        del day[k]
    td_budget = min(td_budget, TD_DAY - day.get(today, 0))   # several runs a day in filing weeks share one budget
    used = 0
    for t in needed_tickers():
        if used >= td_budget or not TD:
            break
        if pst.get(t, "")[:10] >= today or pst.get(t, "").startswith("none:" + today[:7]):
            continue
        try:
            j = get(f"https://api.twelvedata.com/time_series?symbol={t}&interval=1day&start_date=2020-10-01"
                    f"&outputsize=5000&adjust=splits&apikey={TD}")
            used += 1
            day[today] = day.get(today, 0) + 1
            if not j or j.get("status") != "ok":
                pst[t] = "none:" + today
                continue
            rows = sorted((v["datetime"][:10], v["close"]) for v in j["values"])
            with (PX / f"{t}.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["date", "close"])
                w.writerows(rows)
            pst[t] = today
        except Exception as e:  # noqa: BLE001
            print(t, str(e)[:100])
        save_state(st)
    print("Twelve Data calls:", used)
    # latest close of every listed US stock (one call): used for P&L
    if MK:
        for back in range(0, 6):
            d = (date.today() - timedelta(days=back)).isoformat()
            try:
                j = get(f"https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/{d}?adjusted=true&apiKey={MK}",
                        headers={"User-Agent": "crash-triage"}, tries=2) or {}
            except Exception as e:  # noqa: BLE001
                print("massive", d, str(e)[:80])
                j = {}
            res = j.get("results") or []
            if len(res) > 1000:
                (D / "latest.json").write_text(json.dumps({"date": d, "close": {r["T"]: r["c"] for r in res if r.get("c")}},
                                                          separators=(",", ":")))
                print("latest closes", d, len(res))
                break
            time.sleep(13)


# ------------------------------------------------------------------------------------------- build
def chain(rs):
    out = 1.0
    for r in rs:
        out *= 1 + r
    return out - 1


def ann(c, years):
    return (1 + c) ** (1 / years) - 1 if c > -1 else None


def qret(key, a, b):
    pa, _ = close_on(key, a)
    pb, db = close_on(key, b)
    if not pa or not pb:
        return None
    return pb / pa - 1


def fund_returns(h, fg):
    """{quarter end q: (mw, ew, covered share)} for quarters whose START weights (13F at q-1) exist."""
    ps = sorted(h)
    out = {}
    for a in ps:
        if a < WINDOW_FROM:
            continue
        b = nextq(a)
        if b > LAST_Q:
            continue
        rows = top20(h[a]["rows"])
        tot = sum(r[3] for r in rows)
        num = den = 0.0
        ews = []
        for r in rows:
            k, _, _ = security(r[0], fg, r[1])
            x = qret(k, a, b)
            if x is None:
                continue
            num += r[3] * x
            den += r[3]
            ews.append(x)
        if den > 0:
            out[b] = (num / den, sum(ews) / len(ews), den / tot if tot else 0)
    return out


def actual_px(key, ticker, latest):
    """Latest close as traded: Massive grouped daily by ticker, else the stored series' last close (stored series
    are split-adjusted to today, so their last close is the traded one)."""
    if ticker and ticker in latest["close"]:
        return latest["close"][ticker], latest["date"]
    ds, cs = series(key)
    return (cs[-1], ds[-1]) if ds else (None, None)


def portfolio(cik, h, fg, latest):
    """Latest 13F positions with activity vs the previous 13F and an estimated average cost."""
    ps = sorted(h)
    pos = {}
    for q in ps:
        rows = {r[0]: r for r in h[q]["rows"]}
        for cu in list(pos):
            if cu not in rows:
                del pos[cu]
        for cu, r in rows.items():
            sh, v = r[4], r[3]
            px = v / sh if sh else None
            if cu not in pos:
                pos[cu] = {"sh": sh, "cost": px, "px": px, "first": q}
                continue
            p = pos[cu]
            ratio = sh / p["sh"] if p["sh"] else 1
            if px and p["px"] and (ratio >= 1.9 or ratio <= 0.55) and abs(math.log((px / p["px"]) * ratio)) < math.log(1.6):
                p["sh"] *= ratio                      # split or reverse split: same position on a new share basis
                p["cost"] = p["cost"] / ratio if p["cost"] else None
            if sh > p["sh"] and px:
                p["cost"] = ((p["cost"] or px) * p["sh"] + px * (sh - p["sh"])) / sh
            p["sh"], p["px"] = sh, px
    last, prev = ps[-1], (ps[-2] if len(ps) > 1 else None)
    prow = {r[0]: r for r in h[prev]["rows"]} if prev else {}
    ptot = sum(r[3] for r in prow.values())
    rows = h[last]["rows"]
    tot = sum(r[3] for r in rows)
    out = []
    for r in sorted(rows, key=lambda r: -r[3]):
        cu = r[0]
        k, t, nm = security(cu, fg, r[1])
        p0 = prow.get(cu)
        if not p0:
            act, chg = "new", None
        else:
            sh0 = p0[4]
            chg = r[4] / sh0 - 1 if sh0 else None
            act = "same" if chg is not None and abs(chg) < 0.005 else ("add" if (chg or 0) > 0 else "trim")
        qpx = r[3] / r[4] if r[4] else None
        lp, ld = actual_px(k, t, latest)
        cost = pos.get(cu, {}).get("cost")
        w = r[3] / tot if tot else 0
        w0 = (p0[3] / ptot if ptot else 0) if p0 else 0
        out.append({"t": t, "n": (nm or r[1])[:48], "cu": cu, "w": w, "w0": w0, "dw": w - w0, "v": r[3], "sh": r[4],
                    "a": act, "chg": chg, "dv": (r[4] - (p0[4] if p0 else 0)) * (qpx or 0),
                    "qpx": qpx, "px": lp, "cost": cost, "pl": (lp / cost - 1) if lp and cost else None,
                    "since": (lp / qpx - 1) if lp and qpx else None, "first": pos.get(cu, {}).get("first")})
    sold = []
    for cu, p0 in prow.items():
        if cu not in {r[0] for r in rows}:
            k, t, nm = security(cu, fg, p0[1])
            sold.append({"t": t, "n": (nm or p0[1])[:48], "v": p0[3]})
    sold.sort(key=lambda x: -x["v"])
    have = [x for x in out if x["px"] and x["cost"]]
    cost = sum(x["sh"] * x["cost"] for x in have)
    pl = sum(x["sh"] * x["px"] for x in have) / cost - 1 if cost else None    # whole portfolio vs estimated cost
    return {"period": last, "prev": prev, "filed": h[last]["filed"], "value": tot, "n": len(rows), "rows": out,
            "sold": sold[:25], "pl": pl, "pl_cov": (sum(x["v"] for x in have) / tot) if tot else None}


LAST_Q = "9999-12-31"


def build():
    global LAST_Q
    fg = json.loads(FIGI.read_text()) if FIGI.exists() else {}
    latest = json.loads((D / "latest.json").read_text()) if (D / "latest.json").exists() else {"date": "", "close": {}}
    xbi_last = closes("XBI")[0][-1]
    # last quarter-end with a full quarter of prices
    LAST_Q = [q for q in qends("2020-12-31", xbi_last) if q <= xbi_last][-1]
    qs = [q for q in qends("2021-03-31", LAST_Q)]
    q5, q3 = qs[-YEARS5:], qs[-YEARS3:]
    bench = {}
    for t in ("SPY", "XBI"):
        bq = {}
        for q in qs:
            bq[q] = qret(t, prevq(q), q)
        bench[t] = bq
    def stats(rq):
        r5 = [rq[q][0] for q in q5]
        e5 = [rq[q][1] for q in q5]
        r3 = [rq[q][0] for q in q3]
        e3 = [rq[q][1] for q in q3]
        c5, c3 = chain(r5), chain(r3)
        blocks = [chain(r5[4 * i:4 * i + 4]) for i in range(BLOCKS)]
        return {"c5": c5, "a5": ann(c5, 5), "e5": ann(chain(e5), 5), "c3": c3, "a3": ann(c3, 3), "e3": ann(chain(e3), 3),
                "blocks": blocks, "lastq": r5[-1]}
    bs = {t: stats({q: (bench[t][q], bench[t][q], 1) for q in qs}) for t in bench}
    rows, skipped, honor = [], [], []
    for c in candidates():
        cik = c["cik"].zfill(10)
        h = holdings(cik)
        if c.get("type") == "honorary":                  # shown whatever their record: own section, rank "H"
            if not h:
                continue
            rq = fund_returns(h, fg)
            have = [q for q in qs if q in rq]
            e = {"cik": cik, "name": c["name"], "manager": c.get("manager", ""), "type": "honorary", "rank": "H",
                 "since": have[0] if have else None, "c5": None, "a5": None, "c3": None, "a3": None, "beat": None}
            if all(q in rq for q in q5):
                s = stats(rq)
                e.update({k: s[k] for k in ("c5", "a5", "e5", "c3", "a3", "e3", "blocks", "lastq")})
                e["beat"] = sum(1 for i in range(BLOCKS) if s["blocks"][i] > bs["XBI"]["blocks"][i])
            elif all(q in rq for q in q3):
                r3 = [rq[q][0] for q in q3]
                e.update({"c3": chain(r3), "a3": ann(chain(r3), 3), "lastq": r3[-1]})
            if have:
                cs = chain([rq[q][0] for q in have])
                e.update({"cs": cs, "as": ann(cs, len(have) / 4), "ns": len(have)})
            e["coverage"] = statistics.median(rq[q][2] for q in have) if have else None
            honor.append(e)
            continue
        if not h or sum(r[3] for r in h[max(h)]["rows"]) < MIN_VAL:
            skipped.append({"name": c["name"], "why": "latest 13F below $500M"})
            continue
        rq = fund_returns(h, fg)
        if not all(q in rq for q in q5):
            skipped.append({"name": c["name"], "why": "13F missing for %d of the last 20 quarters" % sum(q not in rq for q in q5)})
            continue
        s = stats(rq)
        s["beat"] = sum(1 for i in range(BLOCKS) if s["blocks"][i] > bs["XBI"]["blocks"][i])
        s["consistent"] = s["a5"] > bs["XBI"]["a5"] and s["a5"] > bs["SPY"]["a5"] and s["beat"] >= MIN_BLOCKS
        s["coverage"] = statistics.median(rq[q][2] for q in q5)
        s["quarters"] = [[q, rq[q][0], rq[q][1]] for q in q5]
        rows.append({"cik": cik, "name": c["name"], "manager": c.get("manager", ""), "type": c.get("type", ""), **s})
    rows.sort(key=lambda r: -r["a5"])
    top = [r for r in rows if r["consistent"] and r["type"] != "venture"][:SHOW]   # venture firms: listed, not ranked
    st = state()
    st["final"] = [r["cik"] for r in top] + [e["cik"] for e in honor]
    save_state(st)
    funds = []
    for i, r in enumerate(top, 1):
        h = holdings(r["cik"])
        pf = portfolio(r["cik"], h, fg, latest)
        funds.append({**r, "rank": i, "pf": pf})
    for e in honor:
        e["pf"] = portfolio(e["cik"], holdings(e["cik"]), fg, latest)
    # accumulation across the top funds, latest 13F quarter
    period = max((f["pf"]["period"] for f in funds), default="")      # honorary funds may lag; the top funds set the quarter
    acc = {}
    for f in funds + [e for e in honor if e["pf"]["period"] == period]:
        for x in f["pf"]["rows"]:
            a = acc.setdefault(x["cu"][:6] + (x["t"] or x["n"]), {"t": x["t"], "n": x["n"], "new": [], "add": [], "trim": [],
                                                                  "hold": [], "dv": 0.0, "v": 0.0, "qpx": x["qpx"],
                                                                  "px": x["px"], "since": x["since"], "w": []})
            a["v"] += x["v"]
            a["w"].append(x["w"])
            if x["a"] in ("new", "add"):
                a.setdefault("by", []).append({"f": f["name"], "cik": f["cik"], "r": f["rank"], "w": x["w"], "dw": x["dw"],
                                               "a": x["a"]})
            if x["a"] in ("new", "add", "trim"):
                a[x["a"]].append(f["name"])
            else:
                a["hold"].append(f["name"])
            a["dv"] += x["dv"]
    intel = []
    for a in acc.values():
        buyers = len(a["new"]) + len(a["add"])
        if buyers < 2 or a["dv"] <= 0:
            continue
        a["by"] = sorted(a.get("by", []), key=lambda b: -b["w"])          # biggest conviction first
        intel.append({**a, "buyers": buyers, "holders": len(a["new"]) + len(a["add"]) + len(a["trim"]) + len(a["hold"]),
                      "w": max(a["w"]), "fresh": a["since"] is not None and a["since"] <= RUNUP})
    intel.sort(key=lambda a: (-a["buyers"], -a["dv"]))
    # top concentrated positions: each fund's 5 largest holdings above 2.5% of its portfolio, bought or not
    conc = {}
    for f in funds + [e for e in honor if e["pf"]["period"] == period]:
        for x in sorted(f["pf"]["rows"], key=lambda x: -x["w"])[:CONC_TOP]:
            if x["w"] <= CONC_MIN:
                continue
            c = conc.setdefault(x["cu"][:6] + (x["t"] or x["n"]), {"t": x["t"], "n": x["n"], "qpx": x["qpx"], "px": x["px"],
                                                                   "since": x["since"], "by": []})
            c["by"].append({"f": f["name"], "cik": f["cik"], "r": f["rank"], "w": x["w"], "dw": x["dw"], "a": x["a"],
                            "pl": x["pl"]})
    conc = sorted(conc.values(), key=lambda c: (-len(c["by"]), -max(b["w"] for b in c["by"])))
    for c in conc:
        c["by"].sort(key=lambda b: -b["w"])
        c["owners"] = len(c["by"])
    since = {t: (lambda p0, p1: (p1[0] / p0[0] - 1) if p0[0] and p1[0] else None)(close_on(t, period), close_on(t, "9999"))
             for t in ("XBI", "SPY")}
    out = {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "last_q": LAST_Q, "q5": [q5[0], q5[-1]],
           "q3": [q3[0], q3[-1]], "period": period, "latest": latest["date"], "bench": bs, "bench_since": since,
           "funds": funds, "honorary": honor, "others": [{k: r[k] for k in ("name", "type", "a5", "a3", "beat", "consistent", "coverage")} for r in rows
                                      if r not in top], "skipped": skipped, "intel": intel[:40], "conc": conc,
           "n_candidates": sum(1 for c in candidates() if c.get("type") != "honorary"), "source": (D / "source.txt").read_text().strip() if (D / "source.txt").exists() else "", "rule": {"top": TOP, "blocks": BLOCKS, "min_blocks": MIN_BLOCKS, "runup": RUNUP}}
    OUT.write_text(json.dumps(out, separators=(",", ":"), default=lambda x: None))
    print("funds:", len(rows), "with a 5-year record;", sum(r["consistent"] for r in rows), "consistent; shown", len(funds),
          "| skipped", len(skipped), "| accumulated by 2+ funds:", len(intel))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["collect", "prices", "build"])
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--td", type=int, default=300)
    ap.add_argument("--figi", type=float, default=15)
    a = ap.parse_args()
    D.mkdir(parents=True, exist_ok=True)
    if a.step == "collect":
        collect(a.minutes, a.figi)
    elif a.step == "prices":
        prices(a.td)
    else:
        build()
