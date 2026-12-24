"""
Top biotech investors: 13F records, current portfolios and this quarter's accumulation (owner-only page).

Public data only (SEC 13F filings, public prices). WRDS chose the candidate funds and checked the method
(stock-screener docs/research/equity/BIOTECH_HF_LEADERBOARD_REGISTRATION.md); no WRDS number is stored here.

Method (hedgefollow.com's "manager-weighted" return, START weights, as verified against the site on 2026-11-19):
  each quarter q, the fund's 20 largest 13F stock positions by reported value at the end of quarter q-1 (options
  left out), each one's price return from the last close on or before the end of q-1 to the last close on or before
  the end of q (a stock that stopped trading: its last close), value-weighted (MW) and equal-weighted (EW);
  quarters chained. 5 years = the last 20 quarters with a result, 3 years = the last 12.
Shown (ranked tabs) = 5-year annualised MW above the sector fund and above SPY over the same quarters AND ahead of the
  sector fund in at least 3 of the 5 four-quarter blocks, the coverage rule below, and the peer rules: at least 8
  positions, the largest at most 40% of the top 20, under 20% of the 13F in funds and ETFs (medians over the 20
  quarters). Ordered by 5-year MW, with no rank labels: the filter does not tell skill from luck (stock-screener
  fund_tracker/review_2026-12-08, 3.1). Luck odds per fund (luck): the share of simulated no-skill funds with the
  fund's own quarterly swings around the sector fund that pass the same filter. Special situations is not ranked:
  activist, distressed and merger funds are listed by 13F value (their 13F long list is not their record).
Prices (2026-12-09; reasons, checks and before / after in stock-screener docs/research/equity/fund_tracker/):
  1. Daily price file, guarded (qret): the price at each quarter end must be at most a week old (an older one = the
     security was not trading, or the ticker's file holds another company's earlier history); a security that
     stopped trading inside the quarter exits at its last close; no one-day move of 20x up / 50x down in between.
  2. The file must be the security (fits): its quarterly returns are compared with the filings' own prices; a file
     that matches fewer than half of 4+ quarters is dropped, and a file reached only by CUSIP prefix under another
     company name must have matched. A split the vendor has not carried through the file is repaired from the
     filings (repair).
  3. No usable file: the quarter-end price in the filings themselves (13F value / shares), when two or more filers
     agree within 3% at both quarter ends (filing_prices, filing_ret; splits read from holders' share counts).
  4. Otherwise the holding is unpriced and left out of that quarter. Coverage rule: a fund is ranked only if at least
     80% of its top-20 value is priced in every one of the 20 quarters; the rest are listed with the failing quarter.
  The newest quarter is used once the ticker files have been refetched after it (last_quarter).
After-filing return (after_filing): the same top 20 bought at the first close after each 13F was filed and held to
  the first close after the next filing, with the sector benchmark over the same dates. Daily prices only.
Estimated average cost (break-even), HedgeFollow style: positions tracked by company (CUSIP changes merged), shares put on
  today's share basis using the split-adjusted price series; shares added in a quarter priced at that quarter's
  average close (13F quarter-end price before daily prices exist); sales leave the average unchanged. P&L = latest / cost - 1.
Conviction buys (buys): per stock, the listed funds whose latest 13F shows a new position of 2%+ of the book or shares
  bought worth 1%+ of the book at the quarter-end price (not weight moved by price), ordered by the share of the book
  bought; positions disclosed late in a NEW HOLDINGS amendment are flagged, as are priced share sales by the company
  in the quarter and the listed funds' combined share of the company (biotech universe, from the screener's records).
  Funds and ETFs are left out. Large sales (sells): positions of 2%+ sold out, or shares worth 1%+ of the book sold.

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

# Books (tabs of the fund site): same method, own candidate funds, own sector benchmark. Pick with FUNDS_BOOK.
BOOKS = {"biotech": {"dir": "funds", "bench": "XBI", "key": "XBI", "min_val": 5e8, "extra": []},
         "resources": {"dir": "funds_resources", "bench": "XME", "key": "T:XME", "min_val": 2.5e8, "extra": ["XME", "GDX"]},
         "energy": {"dir": "funds_energy", "bench": "XLE", "key": "T:XLE", "min_val": 2.5e8, "extra": ["XLE"]},
         "financials": {"dir": "funds_financials", "bench": "XLF", "key": "T:XLF", "min_val": 2.5e8, "extra": ["XLF"]},
         "tech": {"dir": "funds_tech", "bench": "XLK", "key": "T:XLK", "min_val": 2.5e8, "extra": ["XLK"]},
         "special": {"dir": "funds_special", "bench": "IWM", "key": "T:IWM", "min_val": 2.5e8, "extra": ["IWM"],
                     "ranked": False},     # activist / distressed / merger funds: the 13F long list is not their record
         "generalist": {"dir": "funds_generalist", "bench": "SPY", "key": "SPY", "min_val": 1e9, "extra": [], "show": 25}}
BOOK = os.environ.get("FUNDS_BOOK", "biotech")
CFG = BOOKS[BOOK]
D0 = DATA / "funds"                      # shared by all books: CUSIP map, prices, latest closes, Twelve Data budget
D = DATA / CFG["dir"]                    # this book: candidates, 13F filings, state, output
CAND = D / "candidates.csv"
F13 = D / "13f"
FIGI = D0 / "figi.json"
PX = D0 / "prices"
SECT = D0 / "sec_tickers.json"           # SEC company_tickers_exchange.json (public): name -> ticker fallback
LATEST = D0 / "latest.json"
TDB = D0 / "td_budget.json"              # Twelve Data calls used today, across books and runs
STATE = D / "state.json"
OUT = D / "funds.json"
HIST_FROM = "2013-06-30"                  # 13F information tables are XML from mid-2013
WINDOW_FROM = "2020-12-31"                # first weights of the 5-year window (+ spare quarters)
TOP, YEARS5, YEARS3, BLOCKS, MIN_BLOCKS, RUNUP, SHOW = 20, 20, 12, 5, 3, 0.20, 20
MIN_VAL = CFG["min_val"]
CONC_TOP, CONC_MIN = 5, 0.025            # concentrated positions: each fund's 5 largest, above 2.5% of its portfolio
TD_DAY = 400                             # Twelve Data calls a day for the fund site, all books and runs: the plan allows
                                         # 800 a day and the screener's price job takes up to 380 (prices.yml)
TD_FAILS = 3                             # failed Twelve Data calls in a row (outage, bad answer) end a run's price step
TD = os.environ.get("TWELVEDATA_API_KEY", "")
MK = os.environ.get("MASSIVE_API_KEY", "")
FIGI_KEY = os.environ.get("OPENFIGI_API_KEY", "")
DOLLARS_FROM = "2023-01-03"                # 13F values are in $ thousands before this filing date, whole $ after
# US venues in OpenFIGI's exchange-code list (checked 2026-12-24). A CUSIP that no longer maps under the composite
# code "US" (bought, merged, re-registered) can still map on a single venue (Frontier: FYBR on UB and UX only).
US_EXCH = {"US", "UA", "UB", "UC", "UD", "UE", "UF", "UI", "UJ", "UL", "UM", "UN", "UO", "UP", "UQ", "UR", "UT", "UU",
           "UV", "UW", "UX", "VF", "VJ", "VK", "VL", "VT", "VY", "OC", "OD", "PQ"}
PRIMARY = ["US", "UN", "UW", "UQ", "UR", "UA", "UP"]   # preferred listing when a CUSIP maps on several venues
# Price guards, prices from the filings, coverage rule, after-filing return (2026-12-09; reasons and tests in
# stock-screener docs/research/equity/fund_tracker/review_2026-12-08 and fixes_2026-12-09).
STALE = 7                                # days: a close counts for a date only if it is at most this much older
JUMP_UP, JUMP_DN = 20.0, 50.0            # one-day move beyond these inside a holding period = two securities in one file
FIT_TOL = 0.05                           # a price file matches the filings in a quarter if its return is within this
MIN_COV = 0.80                           # ranked only if every one of the 20 quarters has this share of the top-20 value priced
FIL_LO, FIL_HI = -0.95, 4.0              # a quarterly return read from the filings outside these bounds = reporting error
FIL_MIN, FIL_TOL = 2, 0.03               # filers that must agree (within 3% of the median) on a quarter-end price
# split factors looked for in holders' share counts: forward n:1, and reverse 1:n from 1:5 (reported under the old
# CUSIP for a quarter; "sold exactly half" is too common a trade to read 1:2 to 1:4 from the counts)
FACTORS = [1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 10.0, 15.0, 20.0, 25.0, 50.0] + \
          [1.0 / n for n in (5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 50)]
READY_DAYS, READY_SHARE = 25, 0.01       # the newest quarter is used once under 1% of the top-20 value waits for a
                                         # refreshed price file, or 25 days after the quarter end
# Review fixes of 2026-12-24 (stock-screener docs/research/equity/fund_tracker/fixes_2026-12-24/FIXES.md):
# peer rules: a copied top 20 is a fund's record only if it is a spread of stock picks. Medians over the 20 quarters.
PEER_MIN_N, PEER_MAX_W, PEER_MAX_FUNDS = 8, 0.40, 0.20   # positions in the 13F; largest share of the top 20; funds/ETFs
COMMODITY_TRUST = re.compile(r"PHYSICAL|GOLD TR|SILVER TR|GOLD SHARES|PLATINUM|PALLADIUM|URANIUM|BULLION")
# conviction: a buy counts when it is a new position of 2% of the book or more, or shares bought worth 1% of the book
# or more (quarter-end price); a sale counts when a position of 2%+ is sold out or shares worth 1%+ are sold
BUY_NEW, BUY_ADD, SELL_EXIT, SELL_CUT = 0.02, 0.01, 0.02, 0.01
LUCK_DRAWS = 200000                      # simulated no-skill funds behind the luck odds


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


def _shift(d, k):
    return (date.fromisoformat(d) + timedelta(days=k)).isoformat()


def candidates():
    return [r for r in csv.DictReader(CAND.open())] if CAND.exists() else []


def state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(st):
    STATE.write_text(json.dumps(st, indent=1, sort_keys=True))


# ------------------------------------------------------------------------------------------- collect (SEC + FIGI)
def thirteenf_list(cik):
    """13F filings per period: [(period, filed, accession of the original 13F-HR, [(filed, accession) of 13F-HR/A])]."""
    s = get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json") or {}
    pages = [s.get("filings", {}).get("recent", {})]
    pages += [get(f"https://data.sec.gov/submissions/{fl['name']}") or {} for fl in s.get("filings", {}).get("files", [])]
    seen, amend = {}, {}
    for p in pages:
        for form, fd, rd, acc in zip(p.get("form", []), p.get("filingDate", []), p.get("reportDate", []),
                                     p.get("accessionNumber", [])):
            if form == "13F-HR" and rd and (rd not in seen or fd < seen[rd][0]):
                seen[rd] = (fd, acc)
            elif form == "13F-HR/A" and rd:
                amend.setdefault(rd, []).append((fd, acc))
    return sorted((rd, fd, acc, sorted(amend.get(rd, []))) for rd, (fd, acc) in seen.items())


def amend_type(cik, acc, st):
    """RESTATEMENT (replaces the whole table) or NEW HOLDINGS (adds rows), from the amendment's cover page; cached."""
    at = st.setdefault("amend", {})
    if acc not in at:
        b = get(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/primary_doc.xml", raw=True) or b""
        m = re.search(rb"<(?:\w+:)?amendmentType>\s*([A-Z ]+?)\s*<", b)
        at[acc] = m.group(1).decode() if m else ""
    return at[acc]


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
        lp = F13 / cik / "_list.json"
        old_format = lp.exists() and any(len(x) == 3 for x in json.loads(lp.read_text()))   # lists without amendments
        if done.get(cik, "") < date.today().isoformat() or old_format:
            try:
                lst = [list(x) for x in thirteenf_list(cik)]
                pc = (c.get("prev_cik") or "").strip()
                if pc:                                   # same manager, earlier 13F filer (e.g. Greenlight -> DME)
                    first = min((x[0] for x in lst), default="9999")
                    lst = sorted(lst + [list(x) + [pc.zfill(10)] for x in thirteenf_list(pc) if x[0] < first])
            except Exception as e:  # noqa: BLE001
                print(cik, "list failed", str(e)[:120])
                continue
            (F13 / cik).mkdir(exist_ok=True)
            (F13 / cik / "_list.json").write_text(json.dumps(lst))
            done[cik] = date.today().isoformat()
            save_state(st)
        lst = json.loads((F13 / cik / "_list.json").read_text())
        start = HIST_FROM if cik in final else "2020-09-30"
        for item in lst:
            rd, fd, acc = item[:3]
            src = item[4] if len(item) > 4 else cik      # filer that holds this period
            if rd < start or time.time() > t_end:
                continue
            news = []                                            # NEW HOLDINGS amendments after the latest restatement
            for afd, aacc in (item[3] if len(item) > 3 else []):     # the latest restatement replaces the original
                try:
                    kind = amend_type(src, aacc, st)
                    if kind == "RESTATEMENT":
                        fd, acc, news = afd, aacc, []
                    elif kind == "NEW HOLDINGS":                 # positions disclosed late (confidential treatment
                        news.append((afd, aacc))                 # ended, or left out by mistake): added to the period
                except Exception as e:  # noqa: BLE001
                    print(cik, rd, "amendment check failed", str(e)[:80])
            save_state(st)
            p = F13 / cik / f"{rd}.json"
            j = json.loads(p.read_text()) if p.exists() else {}
            if j.get("accession") != acc:
                try:
                    b = info_table(src, acc)
                    rows = parse_table(b, fd) if b else []
                except Exception as e:  # noqa: BLE001
                    print(cik, rd, "failed", str(e)[:120])
                    continue
                j = {"period": rd, "filed": fd, "accession": acc, "rows": rows}
                print(c["name"][:30], rd, len(rows), "positions")
            had = {x["accession"]: x for x in j.get("late", [])}
            late = []
            for afd, aacc in news:
                if aacc in had:
                    late.append(had[aacc])
                    continue
                try:
                    b = info_table(src, aacc)
                    late.append({"filed": afd, "accession": aacc, "rows": parse_table(b, afd) if b else []})
                    print(c["name"][:30], rd, "late-disclosed positions:", len(late[-1]["rows"]), "filed", afd)
                except Exception as e:  # noqa: BLE001
                    print(cik, rd, "new-holdings amendment failed", str(e)[:100])
                    if aacc in had:
                        late.append(had[aacc])
            if late:
                j["late"] = late
            else:
                j.pop("late", None)
            text = json.dumps(j, separators=(",", ":"))
            if not p.exists() or p.read_text() != text:
                p.write_text(text)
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
    need, top = set(), set()
    for p in F13.glob("*/*.json"):
        if p.name.startswith("_"):
            continue
        j = json.loads(p.read_text())
        rows = j["rows"] + [r for x in j.get("late", []) for r in x["rows"]]
        if j.get("period", "") >= WINDOW_FROM:
            top.update(r[0] for r in top20(rows))
        for r in rows:
            f = have.get(r[0])
            if not f or f.get("v") not in (2, 3, 4) or (f.get("v") == 2 and not f.get("t")) \
                    or (f.get("v") == 3 and not f.get("t") and r[0][:1].isalpha()):
                need.add(r[0])
    # second look on every US venue (US_EXCH widened 2026-12-24) for top-20 CUSIPs the narrower retry left without a
    # ticker; done once per CUSIP ("x")
    need |= {c for c in top if (have.get(c) or {}).get("v") == 3 and not have[c].get("t") and not have[c].get("x")
             and not c[:1].isalpha()}
    need = sorted(need)
    print("CUSIPs to map:", len(need))
    gap = 0.25 if FIGI_KEY else 2.6
    size = 100 if FIGI_KEY else 10
    for i in range(0, len(need), size):
        if time.time() > t_end:
            break
        chunk = need[i:i + size]
        cins = [c for c in chunk if have.get(c, {}).get("v") == 3 and c[:1].isalpha()]   # foreign code: ID_CINS
        retry = [c for c in chunk if have.get(c, {}).get("v") in (2, 3) and c not in cins]  # composite empty: any US venue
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
            data.sort(key=lambda d: PRIMARY.index(d["exchCode"]) if d["exchCode"] in PRIMARY else len(PRIMARY))
            d = data[0] if data else {}
            have[c] = {"t": d.get("ticker", ""), "n": d.get("name", ""), "k": d.get("securityType2") or d.get("securityType", ""),
                       "v": 4 if c in cins else (3 if c in retry else 2)}
            if c in retry:
                have[c]["x"] = 1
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


def _same_name(a, b):
    """Same company by name: the first four letters or digits agree (13F issuer names are abbreviated)."""
    a, b = (re.sub(r"^THE", "", re.sub(r"[^A-Z0-9]", "", (n or "").upper().replace("&", "AND"))) for n in (a, b))
    return bool(a) and a[:4] == b[:4]


def security(cusip, fg, name="", asof=None):
    """(price key, ticker, name): price key = universe CIK, 'SPY'/'XBI', 'T:<ticker>' (data/funds/prices) or None.
    name = the 13F issuer name: used only when the CUSIP has no ticker mapping. asof = a date the security must still
    trade on: a universe price file that ended more than 10 days before it belongs to an earlier company with the
    same ticker (reused tickers), so the ticker's own feed is used instead.
    A price file is used only while it fits the CUSIP (fits(): its quarterly returns against the filings' own
    prices). A file reached only through the CUSIP's first six characters, under another company name, has to prove
    itself: the screener's CUSIP list also holds companies' stakes in OTHER companies (Gilead for Galapagos, Caribou
    for Intellia), and a reverse merger keeps the file under a new name (Aerovate -> Jade), so names alone cannot
    tell the two apart. A split the vendor has not applied yet is repaired on the way out (repair())."""
    u, by_t, by6 = uni_maps()
    f = fg.get(cusip) or {}
    t = (f.get("t") or "").upper().replace("/", ".")
    if f.get("v") not in (2, 3, 4) and not re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", t):
        t = ""                                  # old mapping that picked a foreign listing
    if t in ("SPY", "XBI"):
        return t, t, f.get("n", t)

    def uni(cik, weak):
        if cik and cik in u and (DATA / "prices" / f"{cik}.csv").exists():
            ds = series(cik)[0]
            stale = asof and (not ds or ds[-1] < _shift(asof[:10], -10))
            if (not stale or not t) and fits(cusip, cik, weak and not _same_name(name or f.get("n"), u[cik].get("name"))):
                repair(cusip, cik)
                return cik, (u[cik].get("ticker") or t), (u[cik].get("name") or f.get("n", ""))
        return None

    cik = by_t.get(t) if t else None
    got = uni(cik, False) if cik else (uni(by6[cusip[:6]], True) if cusip[:6] in by6 else None)
    if not got and not t and name:
        by_u, by_s = name_maps()
        k = norm_name(name)
        got = uni(by_u.get(k), False)
        if not got:
            t = by_s.get(k, "")
    if got:
        return got
    if t and fits(cusip, "T:" + t):
        repair(cusip, "T:" + t)
        return "T:" + t, t, f.get("n", "")
    return None, "", f.get("n", "")


_SER = {}


def series(key):
    if key is None:
        return [], []
    if key not in _SER:
        _SER[key] = _series(key)
    return _SER[key]


def _series(key):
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


# ------------------------------------------------------------------------------------------- price guards
_PST = None


def known_to(key):
    """Date up to which a price file is complete: the day a ticker file was fetched ('9999' once the vendor no longer
    has the ticker: the file is final), or the last trading day in the screener's own files (refreshed daily)."""
    global _PST
    if key.startswith("T:"):
        if _PST is None:
            pp = D0 / "prices_state.json"
            _PST = json.loads(pp.read_text()) if pp.exists() else {}
        g = _PST.get(key[2:], "")
        return "9999" if g.startswith("none:") else g
    ds = series("SPY")[0]
    return ds[-1] if ds else ""


def _last_day(key, j):
    """True when row j is the security's last trading day and not just the edge of a file waiting for a refresh:
    the file goes on only after a hole, or it is known to be complete more than a week beyond that day."""
    ds = series(key)[0]
    return j < len(ds) - 1 or known_to(key) > _shift(ds[j], STALE)


def _window(key, i, j):
    """Close ratio between rows i and j of a price file; None when a one-day move in between is too large to be one
    security (a ticker file that changes company half-way)."""
    cs = series(key)[1]
    if i < 0 or j < i or cs[i] <= 0 or cs[j] <= 0:
        return None
    for k in range(i + 1, j + 1):
        if cs[k - 1] <= 0 or not 1 / JUMP_DN < cs[k] / cs[k - 1] < JUMP_UP:
            return None
    return cs[j] / cs[i]


def qret(key, a, b):
    """Price return from quarter end a to quarter end b out of the daily price file, or None. The start price must
    be dated within a week before a: an older one means the security was not trading then, or the file holds another
    company's earlier history under the same ticker. The end price likewise, unless the security stopped trading
    inside the quarter (bought, merged, delisted): then its last close is the exit price."""
    if not key:
        return None
    ds = series(key)[0]
    i, j = bisect_right(ds, a) - 1, bisect_right(ds, b) - 1
    if i < 0 or ds[i] < _shift(a, -STALE):
        return None
    if ds[j] < _shift(b, -STALE) and not (j > i and _last_day(key, j)):
        return None
    r = _window(key, i, j)
    return None if r is None else r - 1


def aret(key, fa, fb):
    """Price return for someone who follows the filings: bought at the first close after a 13F became public (fa),
    held to the first close after the next one did (fb). None when the security could not be bought then (it had
    stopped trading, or the file has no price) or the file fails a guard."""
    if not key:
        return None
    ds = series(key)[0]
    i, j = bisect_right(ds, fa), bisect_right(ds, fb)
    if i >= len(ds) or ds[i] > _shift(fa, STALE):
        return None
    if j >= len(ds) or ds[j] > _shift(fb, STALE):          # no close after the next filing: its last close, if that
        j = bisect_right(ds, fb) - 1                       # was its last trading day
        if j < i or not _last_day(key, j):
            return None
    r = _window(key, i, j)
    return None if r is None else r - 1


# ------------------------------------------------------------------------------------------- prices from the filings
_FIL = None


def filing_prices():
    """Quarter-end prices read from the 13F filings themselves. Every row carries value and shares, so value / shares
    is the price the filer used for that CUSIP at the quarter end; retired CUSIPs that no ticker lookup resolves
    (companies since bought, merged or re-registered) are priced this way. All stored filings of all books are read.
    Returns (P, N, SH): P[cusip][quarter] = median price over filers, kept only when 2+ filers agree within 3% of the
    median (or there is a single filer: N = 1); N = the number of filers that agree; SH[cusip][filer][quarter] = the
    filer's share count (to see splits)."""
    global _FIL
    if _FIL is None:
        px, SH = {}, {}
        for p in DATA.glob("funds*/13f/*/*.json"):
            if p.name.startswith("_"):
                continue
            j = json.loads(p.read_text())
            q = j["period"]
            if q < WINDOW_FROM:
                continue
            agg = {}
            for r in units_fix(j["rows"]):
                if r[3] > 0 and r[4] > 0:
                    x = agg.setdefault(r[0], [0.0, 0.0])
                    x[0] += r[3]
                    x[1] += r[4]
            for c, (v, s) in agg.items():
                px.setdefault(c, {}).setdefault(q, {})[p.parent.name] = v / s     # one price per filer (CIK folder)
                SH.setdefault(c, {}).setdefault(p.parent.name, {})[q] = s
        P, N = {}, {}
        for c, d in px.items():
            for q, by in d.items():
                m = statistics.median(by.values())
                n = sum(abs(v / m - 1) <= FIL_TOL for v in by.values())
                if len(by) == 1 or n >= 2:
                    P.setdefault(c, {})[q] = m
                    N.setdefault(c, {})[q] = n
        _FIL = (P, N, SH)
    return _FIL


def filing_split(cusip, a, b, raw):
    """Split between quarter ends a and b, read from the share counts of the filers who held at both. A split puts
    every holder who did not trade on exactly the same factor and leaves nobody unchanged. Adding half or doubling a
    position are also common trades, so the price has to agree: raw = the filings' price ratio b / a, which a split
    divides by the factor. Returns the factor (2+ holders exactly on it), 1.0 for no split, None when the counts
    could be read either way (then the filings give no return for this quarter)."""
    rat = [d[b] / d[a] for d in filing_prices()[2].get(cusip, {}).values() if a in d and b in d]
    if not rat:
        return 1.0
    hit = lambda f, tol: sum(abs(r / f - 1) < tol for r in rat)             # exact = within 0.1%, near = within 2%
    fell = lambda f: abs(math.log(raw * f)) < abs(math.log(raw))            # the price moved against the share count
    same = hit(1.0, 0.001)
    best = max(FACTORS, key=lambda f: (hit(f, 0.001), hit(f, 0.02)))
    k = hit(best, 0.001)
    if k >= 2 and k >= 5 * same:
        return best if fell(best) or (k >= 3 and 2 * k >= len(rat)) else None
    if any(fell(f) and (hit(f, 0.001) == 1 or hit(f, 0.02) >= 2) and hit(f, 0.02) > same for f in FACTORS):
        return None                                  # one exact holder, or a loose cluster, and the price agrees
    if raw >= 1.8 and max(rat) <= 0.25:
        return None                                  # every count down 75%+ as the price jumps: a reverse split
    med = statistics.median(rat)                     # a split every holder traded around (large, busy stocks): the
    if not same and any(f >= 2 and hit(f, 0.02) and abs(med / f - 1) <= 0.15 and 0.75 <= raw * f <= 1.33 for f in FACTORS):
        return None                                  # counts cluster on a factor that also undoes the price fall
    return 1.0


def filing_ret(cusip, a, b):
    """(price return a -> b read from the filings, number of filers behind it), or (None, 0)."""
    P, N, _ = filing_prices()
    d = P.get(cusip) or {}
    if a not in d or b not in d or d[a] <= 0:
        return None, 0
    raw = d[b] / d[a]
    f = filing_split(cusip, a, b, raw)
    if f is None or not FIL_LO < raw * f - 1 < FIL_HI:
        return None, 0
    return raw * f - 1, min(N[cusip][a], N[cusip][b])


_FIT = {}


def fits(cusip, key, proof=False):
    """Is this price file the security with this CUSIP? Checked against the filings: in a quarter where 2+ filers
    agree on the CUSIP's price at both ends, the file's return should be within 5% of theirs (unrelated companies
    match about one quarter in eight; the same security nearly always, a spin-off quarter aside). With 4+ such
    quarters, a file that matches fewer than half is not this security. proof=True (file reached by the CUSIP's
    first six characters under another company name): used only when it has matched, in 2+ quarters and at least
    half of them; here a single filer's quarter counts too."""
    v = _FIT.get((cusip, key))
    if v is None:
        n = m = n1 = m1 = 0
        d = filing_prices()[0].get(cusip) or {}
        for a in sorted(d):
            b = nextq(a)
            if b not in d:
                continue
            y, k = filing_ret(cusip, a, b)
            x = qret(key, a, b) if y is not None else None
            if x is not None:
                ok = abs((1 + x) / (1 + y) - 1) <= FIT_TOL
                n1, m1 = n1 + 1, m1 + ok
                if k >= FIL_MIN:
                    n, m = n + 1, m + ok
        v = _FIT[(cusip, key)] = (n, m, n1, m1)
    n, m, n1, m1 = v
    if n >= 4 and 2 * m < n:
        return False
    return not proof or (n1 >= 2 and 2 * m1 >= n1)


_FIXED = set()


def repair(cusip, key):
    """A split the price vendor has not carried through the file shows as a one-day move to 1 / factor, with the
    closes before it left on the old share basis. The filings give it away in three ways (each needs 2+ filers
    agreeing on the price at both quarter ends, and one day in the quarter that carries the move):
      1. the holders' share counts show the split (filing_split: 2+ exactly on the factor, nobody unchanged) and the
         file moved over the quarter exactly as the filings' unadjusted price did (IES Holdings, 2:1, Aug 2026);
      2. one holder exactly on the factor, every other holder's count up about as much (they added), nobody
         unchanged, file and filings again move alike; the day must match within 5% (Willis Lease, 3:1, Jul 2026);
      3. the filings show no split, yet the file ends the quarter a whole factor below the price the filers report
         for that day (Mueller Industries, Jun 2026): the file changed share basis, the holders' shares did not.
    The closes before that day are divided by the factor, as the vendor does once it catches up."""
    if (cusip, key) in _FIXED:
        return
    _FIXED.add((cusip, key))
    P, N, SH = filing_prices()
    d = P.get(cusip) or {}
    for a in sorted(d):
        b = nextq(a)
        if b not in d or d[a] <= 0 or min(N[cusip][a], N[cusip][b]) < FIL_MIN:
            continue
        ds, cs = series(key)
        i, j = bisect_right(ds, a) - 1, bisect_right(ds, b) - 1
        if i < 0 or j <= i or ds[i] < _shift(a, -STALE) or ds[j] < _shift(b, -STALE) or cs[i] <= 0 or cs[j] <= 0:
            continue
        raw, m = d[b] / d[a], cs[j] / cs[i]
        alike = abs(m / raw - 1) <= FIT_TOL                 # the file moved as the filings' unadjusted price did
        rat = [x[b] / x[a] for x in SH.get(cusip, {}).values() if a in x and b in x]
        hit = lambda f: sum(abs(r / f - 1) < 0.001 for r in rat)
        f, tol = filing_split(cusip, a, b, raw), 0.15
        if f is None:                                       # 2: one exact holder, the others' counts up about as much
            f = next((g for g in FACTORS if g > 1 and hit(g) == 1), 1.0)
            if not alike or hit(1.0) or len(rat) < 2 or min(rat) < 0.8 * f:
                continue
            tol = 0.05
        elif f == 1.0:                                      # 3: no split for the holders, a whole factor in the file
            f, tol = next((g for g in FACTORS if g > 1 and abs(raw / m / g - 1) <= 0.03), 1.0), 0.05
        elif not alike:                                     # 1, but the file already carries the split
            continue
        if f == 1.0:
            continue
        k = min(range(i + 1, j + 1), key=lambda k: abs(cs[k] / cs[k - 1] * f - 1) if cs[k - 1] > 0 else 9)
        if cs[k - 1] <= 0 or abs(cs[k] / cs[k - 1] * f - 1) > tol:
            continue
        _SER[key] = (ds, [c / f for c in cs[:k]] + cs[k:])
        print("split not carried through the price file, applied from the filings:", key, ds[k], "factor", f)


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
    """{period: filing}. "rows" = what the fund held at the quarter end: the 13F (or its latest restatement) plus
    positions disclosed later in NEW HOLDINGS amendments; "rows0" = the 13F as filed (what a reader saw on the filing
    date); "late" = {cusip: date the late amendment was filed}."""
    out = {}
    for p in sorted((F13 / cik).glob("*.json")):
        if not p.name.startswith("_"):
            j = json.loads(p.read_text())
            j["rows0"] = units_fix(j["rows"])
            have = {r[0] for r in j["rows0"]}
            late, extra = {}, []
            for x in j.get("late", []):
                for r in units_fix(x["rows"]):
                    if r[0] not in have and r[0] not in late:
                        late[r[0]] = x["filed"]
                        extra.append(r)
            j["rows"], j["late"] = j["rows0"] + extra, late
            out[j["period"]] = j
    return out


def top20(rows):
    return sorted(rows, key=lambda r: -r[3])[:TOP]


def needed_tickers():
    fg = json.loads(FIGI.read_text()) if FIGI.exists() else {}
    final = set(state().get("final", []))
    need = {}
    for c in candidates():
        cik = c["cik"].zfill(10)
        h = holdings(cik)
        ps = sorted(h)
        for q in ps:
            if q < WINDOW_FROM:
                continue
            rows = h[q]["rows"] if q == ps[-1] and cik in final else top20(h[q]["rows"])   # shown funds: all current holdings
            for r in rows:
                k, t, _ = security(r[0], fg, r[1], q)
                if k and k.startswith("T:"):
                    need[t] = need.get(t, 0) + r[3] * (1 if r in top20(h[q]["rows"]) else 0.01)
    for t in CFG["extra"]:
        need[t] = float("inf")
    return sorted(need, key=lambda t: -need[t])


def prices(td_budget):
    PX.mkdir(parents=True, exist_ok=True)
    st = state()
    pp = D0 / "prices_state.json"                         # when each ticker was last fetched (shared by the books)
    pst = json.loads(pp.read_text()) if pp.exists() else st.get("prices", {})
    today = date.today().isoformat()
    day = json.loads(TDB.read_text()) if TDB.exists() else {}
    day = {today: day.get(today, 0)}
    td_budget = min(td_budget, TD_DAY - day[today])       # several runs a day and two books share one budget
    lastq = [q for q in qends("2020-12-31", today) if q < today][-1]
    due = max((date.fromisoformat(lastq) + timedelta(days=3)).isoformat(), (date.today() - timedelta(days=30)).isoformat())
    used = fails = 0
    for t in needed_tickers():
        if used >= td_budget or not TD or fails >= TD_FAILS:
            break
        got = pst.get(t, "")
        if got.startswith("none:") and got[5:] >= (date.today() - timedelta(days=30)).isoformat():
            continue
        if got and not got.startswith("none:") and got >= min(due, today):   # fetched after the last quarter end
            continue                                                         # (and within 30 days): latest via Massive
        # A call that fails says nothing about the ticker: it stays due and its file and state stay as they are.
        # Refused for lack of credits (the day's are used up, or the screener's price job is drawing on the same
        # minute's credits): the step ends at once and the rest waits for the next run, so this job backs off
        # instead of slowing the screener's. Any other failure: TD_FAILS in a row end the step. Before 2026-12-09
        # every due ticker was retried five times without counting, which kept one run busy for over two hours.
        try:
            j = get(f"https://api.twelvedata.com/time_series?symbol={t}&interval=1day&start_date=2020-10-01"
                    f"&outputsize=5000&adjust=splits&apikey={TD}", tries=1) or {}
            code = j.get("code")
            refused = code == 429 or "API credits" in str(j.get("message", ""))
            failed = code == 401 or (isinstance(code, int) and code >= 500)
            if failed:
                print(t, "Twelve Data error", code)
        except Exception as e:  # noqa: BLE001
            j, refused, failed = {}, getattr(e, "code", None) == 429, True
            print(t, str(e)[:100])
        if refused:
            print("Twelve Data: no credits left for now, the remaining tickers wait for the next run")
            break
        if failed:
            fails += 1
            continue
        used += 1
        day[today] += 1
        TDB.write_text(json.dumps(day))
        try:
            if j.get("status") != "ok":                   # the vendor does not have this ticker: ask again in 30 days
                pst[t] = "none:" + today
            else:
                rows = sorted((v["datetime"][:10], v["close"]) for v in j["values"])
                with (PX / f"{t}.csv").open("w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["date", "close"])
                    w.writerows(rows)
                pst[t] = today
            fails = 0
        except Exception as e:  # noqa: BLE001
            print(t, str(e)[:100])
        pp.write_text(json.dumps(pst, indent=0, sort_keys=True))
    if fails >= TD_FAILS:
        print("Twelve Data: step ended after", fails, "failed calls in a row")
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
                LATEST.write_text(json.dumps({"date": d, "close": {r["T"]: r["c"] for r in res if r.get("c")}},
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


def row_ret(cusip, key, a, b):
    """(return, source) of one holding over the quarter a -> b: 'm' = the daily price file; 'f' = the filings' own
    quarter-end prices, used when the file has no trustworthy price; (None, '') = unpriced."""
    x = qret(key, a, b)
    if x is not None:
        return x, "m"
    y, n = filing_ret(cusip, a, b)
    if y is not None and n >= FIL_MIN:
        return y, "f"
    return None, ""


def fund_returns(h, fg):
    """{quarter end q: (mw, ew, share of the top-20 value priced, share priced from the filings)} for quarters whose
    START weights (13F at q-1) exist. Unpriced rows are left out and the rest rescaled: the coverage rule in build()
    keeps a fund out of the ranking when too much is left out."""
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
        num = den = fil = 0.0
        ews = []
        for r in rows:
            k, _, _ = security(r[0], fg, r[1], a)
            x, src = row_ret(r[0], k, a, b)
            if x is None:
                continue
            num += r[3] * x
            den += r[3]
            fil += r[3] * (src == "f")
            ews.append(x)
        if den > 0:
            out[b] = (num / den, sum(ews) / len(ews), den / tot if tot else 0, fil / tot if tot else 0)
    return out


def filed_dates(cik):
    """{quarter end: date the ORIGINAL 13F for it was filed} (amendments come later and do not move the date)."""
    p = F13 / cik / "_list.json"
    return {x[0]: x[1] for x in json.loads(p.read_text())} if p.exists() else {}


def after_filing(cik, h, fg, q5, bench_key):
    """What a follower of the filings got over the same 20 quarters: each quarter's top 20 bought at the first close
    after that 13F was filed (about 45 days after the quarter end) and held to the first close after the next one
    was filed; the benchmark over the same dates. Rows with a daily price only (the filings' prices exist at quarter
    ends alone). The newest period ends at the next filing date, or earlier at the last day every live price file
    reaches (ticker files are refetched monthly, so some stop short of a recent filing date). Returns {"af", "bf":
    annualised fund / benchmark, "qf": the same rows counted from the quarter ends as the page's main figure does,
    "cov": lowest quarterly share of the top-20 value covered, "lag": median days from quarter end to filing, "from",
    "to": first and last day} or None."""
    filed = filed_dates(cik)
    R, B, Q, cov, lag, d0, d1 = [], [], [], [], [], None, None
    for b in q5:
        a = prevq(b)
        if a not in h or a not in filed:
            return None
        fa = min(filed[a], _shift(a, 60))
        fb = min(filed.get(b) or _shift(b, 46), _shift(b, 60))
        rows = top20(h[a].get("rows0", h[a]["rows"]))          # as filed: late-disclosed positions were not public yet
        keys = [security(r[0], fg, r[1], a)[0] for r in rows]
        live = [series(k)[0][-1] for k in keys + [bench_key]         # files still running: last day they reach
                if k and series(k)[0] and series(k)[0][-1] > fa and not _last_day(k, len(series(k)[0]) - 1)]
        if live and min(live) <= fb:
            fb = _shift(min(live), -1)                               # a close after fb exists in every one of them
        if fb <= fa:
            return None
        tot = sum(r[3] for r in rows)
        nf = nq = den = 0.0
        for r, k in zip(rows, keys):
            y, x = aret(k, fa, fb), qret(k, a, b)
            if y is None or x is None:
                continue
            nf += r[3] * y
            nq += r[3] * x
            den += r[3]
        by = aret(bench_key, fa, fb)
        if den <= 0 or by is None:
            return None
        R.append(nf / den)
        Q.append(nq / den)
        B.append(by)
        cov.append(den / tot)
        lag.append((date.fromisoformat(filed[a]) - date.fromisoformat(a)).days)
        d0, d1 = d0 or fa, fb
    yrs = (date.fromisoformat(d1) - date.fromisoformat(d0)).days / 365.25
    return {"af": ann(chain(R), yrs), "bf": ann(chain(B), yrs), "qf": ann(chain(Q), len(q5) / 4), "cov": min(cov),
            "lag": statistics.median(lag), "from": d0, "to": d1}


def actual_px(key, ticker, latest):
    """Latest close as traded: Massive grouped daily by ticker, else the stored series' last close (stored series
    are split-adjusted to today, so their last close is the traded one)."""
    if ticker and ticker in latest["close"]:
        return latest["close"][ticker], latest["date"]
    ds, cs = series(key)
    return (cs[-1], ds[-1]) if ds else (None, None)


BIO_RE = re.compile(r"THERAP|PHARM|BIO|GENE|GENOM|MEDICIN|ONCOL|IMMUN|VACCIN|CELL|RNA|CLINIC|BIOSCI|SCIENCES")


def is_bio(key, name):
    """Biotech / pharma holding: in the screener's biotech universe (SIC 2833-2836, 8731), or a drug-developer name."""
    return bool(key and not key.startswith("T:") and key in uni_maps()[0]) or bool(BIO_RE.search((name or "").upper()))


def adj_at(key, q):
    """Split-adjusted close (today's share basis) on the last trading day of the quarter, if the series has it."""
    ds, cs = series(key)
    i = bisect_right(ds, q) - 1
    return cs[i] if i >= 0 and ds[i] >= (date.fromisoformat(q) - timedelta(days=7)).isoformat() else None


def qavg(key, q):
    """Average split-adjusted close over the quarter ending q (HedgeFollow prices a quarter's trades at the quarter's
    average); needs 5+ trading days and a close in the quarter's last week (else None)."""
    ds, cs = series(key)
    i, j = bisect_right(ds, prevq(q)), bisect_right(ds, q)
    if j - i < 5 or ds[j - 1] < (date.fromisoformat(q) - timedelta(days=7)).isoformat():
        return None
    return sum(cs[i:j]) / (j - i)


def snap(g):
    """Split factor between a quarter's share basis and today's: a whole number (forward splits) or 1/whole number
    (reverse splits), within 8%; anything else is a reporting error (None)."""
    if not g or g <= 0:
        return None
    n = round(g) if g >= 1 else round(1 / g)
    c = float(n) if g >= 1 else 1.0 / n
    return c if n and n <= 1000 and abs(math.log(g / c)) < math.log(1.08) else None


def positions(h, fg):
    """{quarter: {key: row}} with one row per company (CUSIP changes and share classes merged), shares put on
    today's share basis. key = price key, else 'C:' + CUSIP. row: sh, v, sh_adj, g, px13, name, cusip, chk."""
    ps = sorted(h)
    out, gs = {}, {}
    for q in ps:
        rows = {}
        lt = h[q].get("late") or {}
        for r in h[q]["rows"]:
            if r[3] <= 0 or r[4] <= 0:
                continue
            k, t, nm = security(r[0], fg, r[1], q)
            key = k or "C:" + r[0]
            x = rows.setdefault(key, {"k": k, "t": t, "n": nm or r[1], "cu": r[0], "sh": 0.0, "v": 0.0, "orig": False, "late": None})
            x["sh"] += r[4]
            x["v"] += r[3]
            if r[0] in lt:
                x["late"] = lt[r[0]]
            else:
                x["orig"] = True
        for key, x in rows.items():
            x["px13"] = x["v"] / x["sh"]
            adj = adj_at(x["k"], q) if x["k"] else None
            x["mkt"] = adj
            x["g"] = snap(x["px13"] / adj) if adj else None
            x["chk"] = bool(adj) and x["g"] is None              # 13F price matches no split factor: reporting error
            gs.setdefault(key, []).append((q, x["g"]))
        out[q] = rows
    for key, L in gs.items():
        for i in range(1, len(L) - 1):                            # a factor that differs from two agreeing neighbours
            (qa, ga), (qb, gb), (qc, gc) = L[i - 1], L[i], L[i + 1]   # is a reporting error, not two splits
            if ga and gb and gc and ga == gc and gb != ga:
                L[i] = (qb, None)
                out[qb][key]["chk"] = True
        known = [(q, g) for q, g in L if g]                       # quarters without a usable factor: nearest known one
        for q, g in L:
            if not g:
                prev = [g2 for q2, g2 in known if q2 <= q]
                nxt = [g2 for q2, g2 in known if q2 > q]
                out[q][key]["g"] = prev[-1] if prev else (nxt[0] if nxt else 1.0)
    for q in out:
        for x in out[q].values():
            x["sh_adj"] = x["sh"] * x["g"]
    return out


def cost_basis(P):
    """Rolling average cost per share (today's basis), HedgeFollow style: each quarter's added shares priced at the
    quarter's average close (quarter-end 13F price when no daily prices); sales leave the average unchanged; a
    position that disappears and comes back starts again. Returns {key: {"cost", "first"}} for the last quarter."""
    pos = {}
    for q in sorted(P):
        rows = P[q]
        for key in list(pos):
            if key not in rows:
                del pos[key]
        for key, x in rows.items():
            px = (qavg(x["k"], q) if x["k"] else None) or x["px13"] / x["g"]
            p = pos.get(key)
            if p is None:
                pos[key] = {"sh": x["sh_adj"], "cost": px, "first": q}
                continue
            if x["sh_adj"] > p["sh"] * 1.005:
                p["cost"] = (p["cost"] * p["sh"] + px * (x["sh_adj"] - p["sh"])) / x["sh_adj"]
            p["sh"] = x["sh_adj"]
    return pos


def portfolio(cik, h, fg, latest):
    """Latest 13F by company: weights, change vs the previous 13F, estimated average cost and P&L."""
    P = positions(h, fg)
    ps = sorted(P)
    last, prev = ps[-1], (ps[-2] if len(ps) > 1 else None)
    cb = cost_basis(P)
    rows, prow = P[last], (P[prev] if prev else {})
    tot, ptot = sum(x["v"] for x in rows.values()), sum(x["v"] for x in prow.values())
    out = []
    for key, x in sorted(rows.items(), key=lambda kv: -kv[1]["v"]):
        p0 = prow.get(key)
        if not p0:
            act, chg = "new", None
        else:
            chg = x["sh_adj"] / p0["sh_adj"] - 1
            act = "same" if abs(chg) < 0.005 else ("add" if chg > 0 else "trim")
        qpx = x["mkt"] or x["px13"] / x["g"]                         # quarter-end price on today's share basis
        lp, ld = actual_px(x["k"], x["t"], latest) if x["k"] else (None, None)
        c = cb.get(key, {})
        cost = c.get("cost")
        w, w0 = x["v"] / tot if tot else 0, (p0["v"] / ptot if ptot and p0 else 0)
        out.append({"key": key, "t": x["t"], "n": (x["n"] or "")[:48], "cu": x["cu"], "w": w, "w0": w0, "dw": w - w0,
                    "v": x["v"], "sh": x["sh"], "a": act, "chg": chg,
                    "dv": (x["sh_adj"] - (p0["sh_adj"] if p0 else 0)) * qpx, "qpx": qpx, "px": lp, "cost": cost,
                    "pl": (lp / cost - 1) if lp and cost else None, "since": (lp / qpx - 1) if lp and qpx else None,
                    "first": c.get("first"), "early": c.get("first") == ps[0], "chk": x["chk"], "sh_adj": x["sh_adj"],
                    "late": None if x["orig"] else x["late"]})
    sold = []
    for key, p0 in prow.items():
        if key in rows:
            continue
        qpx = adj_at(p0["k"], last) if p0["k"] else None
        lp = actual_px(p0["k"], p0["t"], latest)[0] if p0["k"] else None
        sold.append({"key": key, "cu": p0["cu"], "t": p0["t"], "n": (p0["n"] or "")[:48], "v": p0["v"], "w0": p0["v"] / ptot if ptot else 0,
                     "qpx": qpx, "px": lp, "since": (lp / qpx - 1) if lp and qpx else None})
    sold.sort(key=lambda x: -x["v"])
    have = [x for x in out if x["px"] and x["cost"]]
    cost = sum(x["sh_adj"] * x["cost"] for x in have)
    pl = sum(x["sh_adj"] * x["px"] for x in have) / cost - 1 if cost else None    # whole portfolio vs estimated cost
    for x in out:
        del x["sh_adj"]
    return {"period": last, "prev": prev, "filed": h[last]["filed"], "value": tot, "n": len(out), "rows": out,
            "sold": sold[:25], "pl": pl, "pl_cov": (sum(x["v"] for x in have) / tot) if tot else None,
            "first13f": ps[0]}


LAST_Q = "9999-12-31"


# ------------------------------------------------------------------------------------------- review fixes 2026-12-24
def is_fund(cusip, name, fg):
    """An ETF, closed-end fund or other pooled vehicle (OpenFIGI type 'Mutual Fund'), not a company; physical
    commodity trusts count as holdings in the mining book."""
    return (fg.get(cusip) or {}).get("k") == "Mutual Fund" and not (BOOK == "resources" and COMMODITY_TRUST.search((name or "").upper()))


_SHO = {}


def shares_out(key, d):
    """Shares outstanding on the cover page dated nearest the quarter end d, within 120 days before to 75 days after
    (the next 10-Q's cover is usually the nearest; it also catches a company that listed during the quarter); from the
    screener's records, biotech universe only. None when no cover page is that close."""
    if not key or key.startswith(("T:", "C:")) or key in ("SPY", "XBI"):
        return None
    if key not in _SHO:
        p = DATA / "shares" / f"{key}.json"
        _SHO[key] = json.loads(p.read_text()).get("rows", []) if p.exists() else []
    lo, hi = _shift(d, -120), _shift(d, 75)
    rows = [r for r in _SHO[key] if lo <= r[0] <= hi and r[2]]
    if not rows:
        return None
    gap = lambda r: abs((date.fromisoformat(r[0][:10]) - date.fromisoformat(d)).days)
    return min(rows, key=gap)[2]


def peer(h, fg, q5):
    """Is the copied top 20 a record of stock picking? Medians over the 20 quarters (START weights): positions in the
    13F, the largest position's share of the top 20, and the share of the 13F value in funds and ETFs (physical
    commodity trusts count as holdings in the mining book). Returns (stats, reasons the fund is set apart)."""
    n, lw, fs = [], [], []
    for b in q5:
        rows = h[prevq(b)]["rows"]
        tot = sum(r[3] for r in rows) or 1.0
        t20 = top20(rows)
        n.append(len(rows))
        lw.append(max(r[3] for r in t20) / (sum(r[3] for r in t20) or 1.0))
        fs.append(sum(r[3] for r in rows if is_fund(r[0], r[1], fg)) / tot)
    st = {"n": statistics.median(n), "largest": statistics.median(lw), "funds": statistics.median(fs)}
    why = []
    if st["n"] < PEER_MIN_N:
        why.append("%d positions" % st["n"])
    if st["largest"] > PEER_MAX_W:
        why.append("one position is %d%% of the top 20" % round(100 * st["largest"]))
    if st["funds"] >= PEER_MAX_FUNDS:
        why.append("%d%% of the 13F in funds and ETFs" % round(100 * st["funds"]))
    return st, why


_LUCK = None


def _luck_table():
    """Sorted pass scores of LUCK_DRAWS simulated no-skill funds (fixed seed): five four-quarter blocks of log return
    against the sector fund, each N(0, 1) in units of the block's spread; score = the 5-year sum when 3 or more blocks
    are ahead, else minus infinity. P(pass) at hurdle z = share of scores above z."""
    global _LUCK
    if _LUCK is None:
        import random
        rnd = random.Random(20261224)
        sc = []
        for _ in range(LUCK_DRAWS):
            z = [rnd.gauss(0.0, 1.0) for _ in range(BLOCKS)]
            sc.append(sum(z) if sum(1 for v in z if v > 0) >= MIN_BLOCKS else -math.inf)
        _LUCK = sorted(sc)
    return _LUCK


def luck(fund_q, sect_q, spy_q):
    """How often a fund with NO skill and this fund's quarterly swings around the sector fund passes the page's filter
    (ahead of the sector fund and of SPY over 5 years, ahead of the sector fund in 3 of the 5 four-quarter blocks).
    In logs the filter reads: sum of the 20 quarterly excess returns e > max(0, gap to SPY), and 3+ block sums > 0. The
    fund's e are taken as independent normal with mean 0 and the fund's own standard deviation (normal tails: real
    books have fatter ones, which makes luck more likely, not less). Returns (odds, tracking error a year)."""
    e = [math.log1p(f) - math.log1p(b) for f, b in zip(fund_q, sect_q)]
    sd = statistics.stdev(e) if len(e) > 2 else 0.0
    if sd <= 0:
        return None, 0.0
    gap = sum(math.log1p(x) for x in spy_q) - sum(math.log1p(x) for x in sect_q)
    tab = _luck_table()
    z = max(0.0, gap) / (sd * math.sqrt(len(e) / BLOCKS))
    return (len(tab) - bisect_right(tab, z)) / len(tab), sd * 2


def offered(key, a, b):
    """A priced share sale (offering or private placement) the company filed in the quarter a -> b, from the
    screener's financing records (biotech universe only): {"price", "filed"} of the last one, or None."""
    if not key or key.startswith("T:") or key in ("SPY", "XBI"):
        return None
    pr = DATA / "raises" / f"{key}.json"
    if not pr.exists():
        return None
    hit = [z for z in json.loads(pr.read_text()).get("raises", []) if z.get("type") == "priced" and a < z["filed"] <= b
           and (z.get("price") or 0) >= 0.01]
    return {"price": hit[-1]["price"], "filed": hit[-1]["filed"]} if hit else None


def check_out(out):
    """Checks before a book's file is written; a failure keeps the last good file on the site. Returns problems."""
    bad = []
    finite = lambda v: isinstance(v, (int, float)) and math.isfinite(v)
    for f in out["funds"]:
        if out.get("ranked", True):
            if not f.get("ranked") or not f.get("peer_ok") or not f.get("ahead"):
                bad.append("%s shown but does not pass the filter" % f["name"])
            if not finite(f.get("a5")):
                bad.append("%s has no 5-year figure" % f["name"])
            for q, mw, ew, cov in f.get("quarters", []):
                if not finite(mw) or mw > 5.0 or mw < -0.99:
                    bad.append("%s quarter %s return %s: a price error" % (f["name"], q, mw))
    for t, b in out["bench"].items():
        if not all(finite(v) for v in b["blocks"]):
            bad.append("benchmark %s incomplete" % t)
    try:
        json.dumps(out, allow_nan=False, default=lambda x: None)
    except ValueError:
        bad.append("a figure is not a number (NaN or infinity)")
    return bad


def waiting_share(q, fg):
    """Share of the candidates' top-20 value (13F at the quarter before q) whose ticker price file has not been
    fetched since the quarter end q. Ticker files are refetched over the days after a quarter end; until then the
    new quarter has no end price for them."""
    tot = wait = 0.0
    for c in candidates():
        h = holdings(c["cik"].zfill(10))
        a = prevq(q)
        if a not in h:
            continue
        rows = top20(h[a]["rows"])
        v = sum(r[3] for r in rows) or 1.0
        for r in rows:
            k, _, _ = security(r[0], fg, r[1], a)
            tot += r[3] / v
            if k and k.startswith("T:") and series(k)[0] and known_to(k) <= q:
                wait += r[3] / v
    return wait / tot if tot else 0.0


def last_quarter(fg, today=None):
    """The newest quarter end the tables can use: the last one the price files reach, or the one before while the
    ticker files (benchmark included) are still being refetched after it. Gives up waiting after READY_DAYS."""
    last = max(d for k in ("SPY", "XBI") for d in series(k)[0][-1:])
    q = [x for x in qends("2020-12-31", last) if x <= last][-1]
    today = today or date.today().isoformat()
    if today <= _shift(q, READY_DAYS):
        bk = CFG["key"]
        if (bk.startswith("T:") and known_to(bk) <= q) or waiting_share(q, fg) > READY_SHARE:
            print("quarter", q, "not used yet: ticker price files are still being refetched")
            return prevq(q)
    return q


def build():
    global LAST_Q
    fg = json.loads(FIGI.read_text()) if FIGI.exists() else {}
    latest = json.loads(LATEST.read_text()) if LATEST.exists() else {"date": "", "close": {}}
    ranked_tab = CFG.get("ranked", True)
    # last quarter-end with a full quarter of prices
    LAST_Q = last_quarter(fg)
    qs = [q for q in qends("2021-03-31", LAST_Q)]
    q5, q3 = qs[-YEARS5:], qs[-YEARS3:]
    SB = CFG["bench"]                                     # sector benchmark (XBI biotech, XME resources)
    bench = {}
    for t, k in (("SPY", "SPY"), (SB, CFG["key"])):
        bench[t] = {q: qret(k, prevq(q), q) for q in qs}
    if any(v is None for b in bench.values() for v in b.values()):         # a new book before its prices are loaded
        OUT.write_text(json.dumps({"book": BOOK, "bench_name": SB, "pending": "benchmark prices not loaded yet",
                                   "updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}))
        print("benchmark prices missing for", [t for t, b in bench.items() if any(v is None for v in b.values())])
        return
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
    who = lambda c: " · ".join(x for x in (c.get("manager", ""), c.get("style", "")) if x)
    rows, skipped, honor = [], [], []
    for c in candidates():
        cik = c["cik"].zfill(10)
        h = holdings(cik)
        if c.get("type") == "honorary":                  # shown whatever their record, in their own section
            if not h:
                continue
            rq = fund_returns(h, fg)
            have = [q for q in qs if q in rq]
            e = {"cik": cik, "name": c["name"], "manager": who(c), "type": "honorary", "scope": c.get("scope", ""),
                 "since": have[0] if have else None, "c5": None, "a5": None, "c3": None, "a3": None, "beat": None}
            if all(q in rq for q in q5):
                s = stats(rq)
                e.update({k: s[k] for k in ("c5", "a5", "e5", "c3", "a3", "e3", "blocks", "lastq")})
                e["beat"] = sum(1 for i in range(BLOCKS) if s["blocks"][i] > bs[SB]["blocks"][i])
            elif all(q in rq for q in q3):
                r3 = [rq[q][0] for q in q3]
                e.update({"c3": chain(r3), "a3": ann(chain(r3), 3), "lastq": r3[-1]})
            if have:
                cs = chain([rq[q][0] for q in have])
                e.update({"cs": cs, "as": ann(cs, len(have) / 4), "ns": len(have)})
            e["coverage"] = statistics.median(rq[q][2] for q in have) if have else None
            e["cov_min"] = min(rq[q][2] for q in have) if have else None
            e["after"] = after_filing(cik, h, fg, q5, CFG["key"]) if all(q in rq for q in q5) else None
            honor.append(e)
            continue
        if not h or sum(r[3] for r in h[max(h)]["rows"]) < MIN_VAL:
            skipped.append({"name": c["name"], "why": "latest 13F below $%dM" % (MIN_VAL / 1e6)})
            continue
        base = {"cik": cik, "name": c["name"], "manager": who(c), "type": c.get("type", ""), "scope": c.get("scope", ""),
                "value": sum(r[3] for r in h[max(h)]["rows"])}
        if not ranked_tab:                               # holdings page: every fund with a recent 13F is listed
            rows.append(base)
            continue
        rq = fund_returns(h, fg)
        if not all(q in rq for q in q5):
            skipped.append({"name": c["name"], "why": "13F missing for %d of the last 20 quarters" % sum(q not in rq for q in q5)})
            continue
        s = stats(rq)
        s["beat"] = sum(1 for i in range(BLOCKS) if s["blocks"][i] > bs[SB]["blocks"][i])
        s["ahead"] = s["a5"] > bs[SB]["a5"] and s["a5"] > bs["SPY"]["a5"] and s["beat"] >= MIN_BLOCKS
        s["luck"], s["te"] = luck([rq[q][0] for q in q5], [bench[SB][q] for q in q5], [bench["SPY"][q] for q in q5])
        s["coverage"] = statistics.median(rq[q][2] for q in q5)
        worst = min(q5, key=lambda q: rq[q][2])            # coverage rule: every quarter needs MIN_COV of the top-20
        s["cov_min"], s["cov_minq"] = rq[worst][2], worst  # value priced, or the fund is listed but not ranked
        s["cov_fil"] = statistics.mean(rq[q][3] for q in q5)
        s["ranked"] = s["cov_min"] >= MIN_COV
        s["peer"], why = peer(h, fg, q5)
        s["peer_ok"], s["peer_why"] = not why, "; ".join(why)
        s["quarters"] = [[q, rq[q][0], rq[q][1], rq[q][2]] for q in q5]
        s["after"] = after_filing(cik, h, fg, q5, CFG["key"])
        rows.append({**base, **s})
    if ranked_tab:
        rows.sort(key=lambda r: -r["a5"])
        top = [r for r in rows if r["ahead"] and r["ranked"] and r["peer_ok"] and r["type"] != "venture"][:CFG.get("show", SHOW)]
        eligible = [r for r in rows if r["type"] != "venture"]
        # ahead of both benchmarks but left out: too much of the top 20 unpriced, or not a spread of stock picks
        unranked = [{"name": r["name"], "a5": r["a5"], "cov_min": r["cov_min"], "cov_minq": r["cov_minq"]}
                    for r in eligible if r["ahead"] and not r["ranked"]]
        apart = [{"name": r["name"], "a5": r["a5"], "why": r["peer_why"]} for r in eligible if r["ahead"] and r["ranked"] and not r["peer_ok"]]
        odds = [r["luck"] for r in eligible if r["luck"] is not None]
        luck_sum = {"funds": len(eligible), "ahead": sum(r["ahead"] for r in eligible), "expected": sum(odds),
                    "median": statistics.median(odds) if odds else None}
    else:
        rows.sort(key=lambda r: -r["value"])
        top = [r for r in rows if r["type"] != "venture"]
        unranked, apart, luck_sum = [], [], None
    st = state()
    st["final"] = [r["cik"] for r in top] + [e["cik"] for e in honor]
    save_state(st)
    funds = []
    for r in top:
        h = holdings(r["cik"])
        pf = portfolio(r["cik"], h, fg, latest)
        funds.append({**r, "pf": pf})
    for e in honor:
        e["pf"] = portfolio(e["cik"], holdings(e["cik"]), fg, latest)
    # this quarter's conviction buys and large sales, concentrated positions: funds that have filed the newest quarter
    period = max((f["pf"]["period"] for f in funds), default="")              # newest quarter any listed fund has filed
    cur = [f for f in funds + honor if f["pf"]["period"] == period]
    mine = lambda f, key, n: f.get("scope") != "biotech" or is_bio(key, n)    # scope=biotech: biotech holdings only
    held_sh = {}
    for f in cur:
        for x in f["pf"]["rows"]:
            held_sh[x["key"]] = held_sh.get(x["key"], 0.0) + x["sh"]
    buys, sells = {}, {}
    for f in cur:
        pf = f["pf"]
        tot = pf["value"] or 1.0
        for x in pf["rows"]:
            if not mine(f, x["key"], x["n"]) or is_fund(x["cu"], x["n"], fg):     # funds and ETFs are not stock picks
                continue
            pts = x["dv"] / tot                          # shares bought or sold, at the quarter-end price, share of the book
            if (x["a"] == "new" and x["w"] >= BUY_NEW) or (x["a"] == "add" and pts >= BUY_ADD):
                so = shares_out(x["key"], period)
                a = buys.setdefault(x["key"], {"t": x["t"], "n": x["n"], "qpx": x["qpx"], "px": x["px"], "since": x["since"],
                                               "by": [], "pts": 0.0, "offer": offered(x["key"], pf["prev"] or "", period),
                                               "held": held_sh[x["key"]] / so if so and held_sh[x["key"]] <= so else None})
                a["by"].append({"f": f["name"], "cik": f["cik"], "w": x["w"], "pts": pts, "a": x["a"], "late": x.get("late"),
                                "own": x["sh"] / so if so and held_sh[x["key"]] <= so else None})   # more than 100%: shares mismatch
                a["pts"] += pts
            elif x["a"] == "trim" and -pts >= SELL_CUT:
                a = sells.setdefault(x["key"], {"t": x["t"], "n": x["n"], "qpx": x["qpx"], "px": x["px"], "since": x["since"], "by": [], "pts": 0.0})
                a["by"].append({"f": f["name"], "cik": f["cik"], "w": x["w"], "pts": -pts, "a": "cut"})
                a["pts"] += -pts
        for x in pf["sold"]:
            if x["w0"] >= SELL_EXIT and mine(f, x["key"], x["n"]) and not is_fund(x["cu"], x["n"], fg):
                a = sells.setdefault(x["key"], {"t": x["t"], "n": x["n"], "qpx": x["qpx"], "px": x["px"], "since": x["since"], "by": [], "pts": 0.0})
                a["by"].append({"f": f["name"], "cik": f["cik"], "w": 0.0, "pts": x["w0"], "a": "exit"})
                a["pts"] += x["w0"]
    for d in (buys, sells):
        for a in d.values():
            a["by"].sort(key=lambda b: -b["pts"])
    buys = sorted(buys.values(), key=lambda a: -a["pts"])
    sells = sorted(sells.values(), key=lambda a: -a["pts"])
    # concentrated positions, grouped by fund in table order: each fund's 5 largest holdings above 2.5% of its
    # portfolio (biotech holdings only for funds marked scope=biotech), with the other funds that also own the stock
    held = {}
    for f in cur:
        for x in f["pf"]["rows"]:
            held.setdefault(x["key"], []).append({"f": f["name"], "cik": f["cik"], "w": x["w"]})
    conc = []
    for f in cur:
        top5 = [x for x in sorted((x for x in f["pf"]["rows"] if mine(f, x["key"], x["n"])), key=lambda x: -x["w"])[:CONC_TOP]
                if x["w"] > CONC_MIN]
        if top5:
            conc.append({"f": f["name"], "cik": f["cik"], "honorary": f.get("type") == "honorary", "scope": f.get("scope", ""), "rows": [
                {k: x[k] for k in ("t", "n", "w", "dw", "a", "pl", "cost", "qpx", "px", "since", "late")} |
                {"also": sorted([o for o in held[x["key"]] if o["cik"] != f["cik"]], key=lambda o: -o["w"])}
                for x in top5]})
    n_filed = {"funds": sum(1 for f in funds if f["pf"]["period"] == period), "of": len(funds)}
    since = {t: (lambda p0, p1: (p1[0] / p0[0] - 1) if p0[0] and p1[0] else None)(close_on(t, period), close_on(t, "9999"))
             for t in (CFG["key"], "SPY")}
    since = {("SPY" if k == "SPY" else SB): v for k, v in since.items()}
    # data health line: how fresh the prices and filings are, how much of the listed funds' newest top 20 is priced
    newest = [f["quarters"][-1][3] for f in funds if f.get("quarters")]
    health = {"prices_to": series("SPY")[0][-1] if series("SPY")[0] else "", "last_q": LAST_Q,
              "filings_checked": max(st.get("lists", {}).values(), default=""),
              "priced_last_q": statistics.median(newest) if newest else None, "waiting": waiting_share(nextq(LAST_Q), fg)
              if nextq(LAST_Q) <= series("SPY")[0][-1] else 0.0}
    keep = ("name", "type", "a5", "a3", "beat", "ahead", "coverage", "cov_min", "ranked", "peer_ok", "peer_why", "luck")
    out = {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "last_q": LAST_Q, "q5": [q5[0], q5[-1]],
           "q3": [q3[0], q3[-1]], "period": period, "latest": latest["date"], "bench": bs, "bench_name": SB, "book": BOOK,
           "bench_since": since, "ranked": ranked_tab, "funds": funds, "honorary": honor,
           "others": [{k: r.get(k) for k in keep} for r in rows if r not in top], "skipped": skipped, "unranked": unranked,
           "apart": apart, "luck": luck_sum, "buys": buys[:40], "sells": sells[:25], "conc": conc, "n_filed": n_filed,
           "health": health, "n_candidates": sum(1 for c in candidates() if c.get("type") != "honorary"),
           "source": (D / "source.txt").read_text().strip() if (D / "source.txt").exists() else "",
           "rule": {"top": TOP, "blocks": BLOCKS, "min_blocks": MIN_BLOCKS, "runup": RUNUP, "min_cov": MIN_COV,
                    "peer": [PEER_MIN_N, PEER_MAX_W, PEER_MAX_FUNDS], "buy": [BUY_NEW, BUY_ADD], "sell": [SELL_EXIT, SELL_CUT]}}
    bad = check_out(out)
    if bad:                                              # keep the last good file on the site; the run is marked failed
        for b in bad[:20]:
            print("CHECK FAILED:", b)
        raise SystemExit("%s: %d check(s) failed, %s not written" % (BOOK, len(bad), OUT.name))
    OUT.write_text(json.dumps(out, separators=(",", ":"), default=lambda x: None))
    if ranked_tab:
        print("funds:", len(rows), "with a 5-year record;", luck_sum["ahead"], "ahead of both benchmarks (luck alone: about",
              round(luck_sum["expected"], 1), ");", sum(r["ranked"] for r in rows), "pass the coverage rule;",
              sum(r["peer_ok"] for r in rows), "pass the peer rules; shown", len(funds), "| not ranked for coverage:",
              len(unranked), "| set apart:", len(apart), "| skipped", len(skipped), "| conviction buys:", len(buys),
              "| large sales:", len(sells))
    else:
        print("funds listed:", len(funds), "| skipped", len(skipped), "| conviction buys:", len(buys), "| large sales:", len(sells))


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
