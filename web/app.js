/* Crashed / Fallen Biotech Screener — static front end (kinds crash, slide). Reads data.json built by pipeline/build_site.py.
   Routes: #/<kind>/<view>  kind = crash | slide; view = screener (default) | backtest | track. Details are in hover text. */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const FACTS = [["ev","EV/Cash"],["programs","Alternative Programs"],["raise","Raise Terms"],["insider","Insider Buy/Sell"],
  ["funds","High Conviction Owners"],["top","Top Performer Owners"],["short","Short Interest"]];
const KIND = {
  crash: {label: "Crashed Biotech Screener", word: "crash", plural: "crashes", facts: [["safety","Safety"], ...FACTS],
    blurb: "a US biotech stock fell 50% or more within 5 trading days, starting with a news day of −25% or worse. Entry = the close on the day the crash is detected"},
  slide: {label: "Fallen Biotech Screener", word: "slide", plural: "slides", facts: FACTS,
    blurb: "a US biotech stock slid 30% below its 6-month high with no single day of −25% or worse (stocks that crashed in the same period are left out). Entry = the first close 30% below the high"}};
const ICON = {g:"✓", r:"✕", n:"–"};
const VERDICT = {
  overdone:["p-good","▲","Buy candidate","var(--g-line)"],
  close:["p-warn","●","Watch","var(--w-line)"],
  justified:["p-crit","■","Avoid","var(--r-line)"],
  tbu:["p-pend","","TBU","var(--axis)"]};
const CALLS = ["overdone","close","justified"];
const OUTCOME = {Winner:"p-good", Recovery:"p-warn", Failure:"p-crit"};
const BUCKETS = {
  safety:["Reported Death","Negative Side Effects","Well Tolerated","N/A"],
  ev:["Below cash","0–1×","1–2×","Over 2×","N/A"],
  programs:["1 trial","2–4 trials","5+ trials","N/A"], raise:["Friendly","Costly","Toxic","N/A"], insider:["Bought","Sold","N/A"],
  funds:["None","1 fund","2+ funds","N/A"], top:["Yes","No","N/A"], short:["Under 5%","5–15%","15%+","N/A"],
  mcap:["Under $50M","$50–300M","$300M–2B","Over $2B","N/A"]};
const pill = v => { const [c,i,t] = VERDICT[v] || VERDICT.tbu; return `<span class="pill ${c}">${i?`<i>${i}</i>`:""}${t}</span>`; };
const dur = c => `${c.days} day${c.days === 1 ? "" : "s"}`;
const pct = v => { if (v == null) return "–"; const r = Math.round(v); return `${r > 0 ? "+" : r < 0 ? "−" : ""}${Math.abs(r)}%`; };
const money = v => v == null ? "N/A" : v >= 1e9 ? `$${(v/1e9).toFixed(1)}B` : v >= 1e7 ? `$${(v/1e6).toFixed(0)}M` : `$${(v/1e6).toFixed(1)}M`;
const usd = v => "$" + Math.round(v).toLocaleString("en-US");
const mcapBucket = v => v == null ? "N/A" : v < 5e7 ? "Under $50M" : v < 3e8 ? "$50–300M" : v < 2e9 ? "$300M–2B" : "Over $2B";
let D = null, K = "crash", SHOW = 60, MODE = "screener", SORT = false, AGO = 0;
const daysAgo = c => Math.round((Date.parse(D.updated.slice(0, 10)) - Date.parse(c.date)) / 864e5);
const items = () => D.kinds[K].items;
const base = () => `#/${K}`;

const tip = $("#tip");
function showTip(e, html){ tip.innerHTML = html; tip.style.opacity = 1;
  const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8), y = e.clientY - tip.offsetHeight - 12;
  tip.style.left = x + "px"; tip.style.top = (y < 8 ? e.clientY + 18 : y) + "px"; }
function hideTip(){ tip.style.opacity = 0; }

function cell(f, wide){ const [k,v,n] = f || ["n","N/A",""], t = n ? ` title="${esc(n)}"` : "";
  return v === "N/A" ? `<td class="f f-na${wide?" wide":""}"${t}>N/A</td>` : `<td class="f f-${k}${wide?" wide":""}${n?" tip":""}"${t}><span class="ic">${ICON[k]||""}</span>${esc(v)}</td>`; }
const th = (label, sub, cls="") => `<th class="${cls}">${label}${sub ? `<div class="hs">${sub}</div>` : ""}</th>`;
const retCell = (c, bt) => c.ret == null ? `<td class="r muted">N/A</td>` :
  `<td class="r" style="white-space:nowrap" title="${esc(`Bought at the close of ${c.call_date}${c.call_date !== c.entry_date ? ", the day it turned Buy" : ", entry"}; valued at ${c.ret_to}${c.stopped ? ` (stopped trading ${c.stopped}, last close)` : ""}${c.xbi_ret != null ? ` · biotech index (XBI) over the same dates ${pct(c.xbi_ret)}` : ""}`)}"><span class="num">${pct(c.ret)}</span>
   ${c.stopped ? `<div class="muted sm">stopped trading ${esc(c.stopped)}</div>` : ""}</td>`;
const companyTip = c => [K === "crash" ? `News day ${c.date} (${pct(c.news_day)} that day)` : `6-month high on ${c.peak_date}, worst single day ${pct(c.news_day)}`,
  `entry close ${c.entry_date}`, c.summary, ...(c.quotes || []).map(q => `“${q}”`)].filter(Boolean).join("\n");

/* ------------------------------------------------------------------ the two tables
   screener = episodes less than a year past entry (return to date); backtest = a full year since entry */
const rowsFor = mode => items().filter(c => mode === "backtest" ? c.played : !c.played);
const bucketOf = (c, k) => k === "mcap" ? mcapBucket(c.mcap) : c.factors?.[k]?.[3] || "N/A";
function viewTable(mode){
  MODE = mode; SHOW = 60; SORT = false; AGO = 0;
  const kd = KIND[K], rows = rowsFor(mode), bt = mode === "backtest", crash = K === "crash";
  const years = [...new Set(rows.map(c => c.date.slice(0,4)))].sort().reverse();
  const trig = [...new Set(rows.map(c => c.cause).filter(Boolean))].sort();
  const opts = k => { const seen = new Set(rows.map(c => bucketOf(c, k))); return (BUCKETS[k] || [...seen].sort()).filter(o => seen.has(o)); };
  const sel = (id, list) => `<select class="hsel" id="${id}"><option value="">All</option>${list.map(([v,l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select>`;
  const cols = kd.facts.map(([k, label, sub]) => k === "insider"
    ? `<th class="fh sortable" id="sort_ins" title="Sort: biggest buy first, biggest sell last">${label} <span id="sort_ic">⇅</span></th>` : th(label, "", "fh")).join("");
  const nT = rows.filter(c => c.verdict === "tbu").length;
  $("#app").innerHTML = `
  <div class="toprow"><div><h1>${bt ? "Backtest" : "Screener"}</h1><div class="muted">${rows.length} times ${kd.blurb}. ${bt
     ? "A full year since the call: total return if bought at the close that day and held one year · Winner ≥ +30%, Recovery 0 to +30%, Failure below 0%"
     : "Less than a year since the call: total return if bought at the close that day, to the latest close"} · a Watch turns Buy candidate when a top performer owner's 13F shows a 2%+ position; its return counts from that filing day${nT ? ` · ${nT} TBU: an input for the entry day is still being collected` : ""}</div></div>
   <div class="filters">
    <select id="fy"><option value="">All years</option>${years.map(y=>`<option>${y}</option>`).join("")}</select>
    <input id="fq" placeholder="Search company or ticker"></div></div>
  <div class="tablewrap"><table class="crash"><thead>
   <tr><th>Company</th><th class="r sortable" id="sort_ago" title="Sort by days since the ${kd.word}">Drawdown <span id="ago_ic">⇅</span></th>${crash ? "<th>What happened</th>" : ""}${th("Market Cap at Entry","","r")}${cols}
    <th>Call</th>${th(bt ? "1-Year Return" : "Return","","r")}${bt ? "<th>Outcome</th>" : ""}</tr>
   <tr class="frow"><th></th><th></th>${crash ? `<th>${sel("ft", trig.map(t => [t, t]))}</th>` : ""}<th>${sel("f_mcap", opts("mcap").map(o => [o,o]))}</th>
    ${kd.facts.map(([k]) => `<th>${sel("f_"+k, opts(k).map(o => [o,o]))}</th>`).join("")}
    <th>${sel("f_verdict", Object.entries(VERDICT).filter(([k]) => rows.some(c => (c.verdict||"tbu") === k)).map(([k,v]) => [k, v[2]]))}</th><th></th>
    ${bt ? `<th>${sel("f_outcome", ["Winner","Recovery","Failure"].map(o => [o,o]))}</th>` : ""}</tr>
  </thead><tbody id="rows"></tbody></table></div>
  <div class="legend"><span class="lg f-g"><span class="ic">✓</span>Did better than other ${kd.plural} a year later</span><span class="lg f-n"><span class="ic">–</span>Neutral</span><span class="lg f-r"><span class="ic">✕</span>Did worse</span><span class="muted">Hover any cell for its source</span>
   <span class="muted" id="cnt"></span></div><div class="more" id="more"></div>`;
  document.querySelectorAll("#fy,#fq,.hsel").forEach(el => el.addEventListener("input", () => { SHOW = 60; fill(); }));
  document.querySelectorAll(".hsel").forEach(el => el.addEventListener("click", e => e.stopPropagation()));
  $("#sort_ins").onclick = () => { SORT = !SORT; AGO = 0; $("#sort_ic").textContent = SORT ? "↓" : "⇅"; $("#ago_ic").textContent = "⇅"; SHOW = 60; fill(); };
  $("#sort_ago").onclick = () => { AGO = AGO === 1 ? -1 : 1; SORT = false; $("#ago_ic").textContent = AGO === 1 ? "↑" : "↓"; $("#sort_ic").textContent = "⇅"; SHOW = 60; fill(); };
  fill();
}
function fill(){
  const kd = KIND[K], bt = MODE === "backtest", crash = K === "crash", val = id => $("#"+id)?.value || "";
  const y = val("fy"), t = val("ft"), q = val("fq").trim().toLowerCase(), v = val("f_verdict"), o = val("f_outcome");
  const keys = ["mcap", ...kd.facts.map(f => f[0])], fv = Object.fromEntries(keys.map(k => [k, val("f_"+k)]));
  const list = rowsFor(MODE).filter(c => (!y || c.date.startsWith(y)) && (!t || c.cause === t) && (!v || (c.verdict||"tbu") === v)
    && (!o || c.outcome === o) && keys.every(k => !fv[k] || bucketOf(c, k) === fv[k])
    && (!q || `${c.name} ${c.ticker} ${c.summary||""}`.toLowerCase().includes(q)));
  if (SORT) list.sort((a, b) => (b.insider_net ?? 0) - (a.insider_net ?? 0));
  if (AGO) list.sort((a, b) => AGO * (daysAgo(a) - daysAgo(b)));          // fewest days ago first, or most
  $("#rows").innerHTML = list.slice(0, SHOW).map(c => `<tr data-id="${c.id}"><td title="${esc(companyTip(c))}"><b>${esc(c.name)}</b><div class="muted sm">${esc(c.ticker)} · ${esc(c.entry_date)}</div></td>
    <td class="r" style="white-space:nowrap"><span class="num">${pct(c.move)}</span><div class="muted sm">${daysAgo(c)} days ago</div></td>
    ${crash ? `<td class="what">${esc(c.summary || "Reading the company's announcement…")}</td>` : ""}
    <td class="r ${c.mcap == null ? "muted" : ""}" style="white-space:nowrap">${money(c.mcap)}${c.price != null ? `<div class="muted sm">$${c.price < 1 ? c.price.toFixed(3) : c.price.toFixed(2)}/share</div>` : ""}</td>
    ${kd.facts.map(f => cell(c.factors?.[f[0]], f[0] === "insider")).join("")}
    <td title="${esc(c.why?.length ? c.why.join(" · ") : c.verdict === "overdone" ? "No going-concern warning, share price $1+, no toxic financing, market cap $50M+, and EV / Cash 1× or less, 2+ high conviction owners, or a top performer owner" : "")}">${pill(c.verdict)}${c.top_pick ? `<div class="sm tp" title="Buy candidate with a top performer owner: fewer losers and higher returns than other Buy candidates, 1998–2023">★ Top pick</div>` : ""}${c.call_date !== c.entry_date ? `<div class="muted sm">from Watch, ${esc(c.call_date)}</div>` : ""}</td>${retCell(c, bt)}
    ${bt ? `<td>${c.outcome ? `<span class="pill ${OUTCOME[c.outcome]}">${c.outcome}</span>` : ""}</td>` : ""}</tr>`).join("") ||
    `<tr><td colspan="20" class="empty">Nothing matches these filters.</td></tr>`;
  $("#cnt").textContent = `Showing ${Math.min(SHOW, list.length)} of ${list.length}.`;
  $("#more").innerHTML = list.length > SHOW ? `<button id="mb">Show more</button>` : "";
  if (list.length > SHOW) $("#mb").onclick = () => { SHOW += 60; fill(); };
}

/* ------------------------------------------------------------------ track record
   Charts follow the style guide: white background, black category axis, light gridlines, 2px lines, labels at the
   last point instead of a legend; Buy candidates in Deep Blue, XBI in the Deep Blue tint. */
function lineChart(el, series, n, xlab, fmt){
  const W = Math.max(520, el.clientWidth), H = 320, left = 56, right = 210, top = 14, bot = 36;
  const ok = v => v != null, last = r => { let j = n - 1; while (j > 0 && !ok(r.path[j])) j--; return j; };
  const all = series.flatMap(s => s.path.slice(0, n).filter(ok)), lo = fmt.lo(Math.min(...all)), hi = fmt.hi(Math.max(...all));
  const x = i => left + i / (n - 1) * (W - left - right), y = v => top + (hi - v) / (hi - lo) * (H - top - bot);
  let s = `<div class="panel"><svg width="${W}" height="${H}">`;
  fmt.ticks(lo, hi).forEach(t => s += `<line x1="${left}" x2="${W-right}" y1="${y(t)}" y2="${y(t)}" stroke="${t===fmt.zero?"var(--black)":"var(--g-pale)"}" stroke-width="${t===fmt.zero?1:.75}"/><text x="${left-8}" y="${y(t)+4}" text-anchor="end">${fmt.tick(t)}</text>`);
  xlab.forEach(([i, l]) => s += `<text x="${x(i)}" y="${H-12}" text-anchor="middle">${esc(l)}</text>`);
  const ends = series.map((r,i) => ({i, y: y(r.path[last(r)])})).sort((a,b) => a.y - b.y); let prev = -1e9;
  ends.forEach(e => { e.ly = Math.max(e.y, prev + 18); prev = e.ly; });
  series.forEach((r, i) => { let d = "", pen = false;
    for (let j = 0; j < n; j++) { const v = r.path[j]; if (!ok(v)) { pen = false; continue; } d += `${pen ? " L" : "M"}${x(j).toFixed(1)},${y(v).toFixed(1)}`; pen = true;
      if (r.dots) s += `<circle cx="${x(j).toFixed(1)}" cy="${y(v).toFixed(1)}" r="3" fill="${r.col}"/>`; }
    s += `<path d="${d}" fill="none" stroke="${r.col}" stroke-width="2"/>`;
    const e = ends.find(z => z.i === i); s += `<text class="lab" x="${x(n-1)+10}" y="${e.ly+4}"><tspan font-weight="700">${fmt.end(r.path[last(r)])}</tspan> ${esc(r.l)}</text>`; });
  s += `<line class="xh" y1="${top}" y2="${H-bot}" stroke="var(--g-mid)" stroke-width=".75" opacity="0"/><rect x="${left}" y="${top}" width="${W-left-right}" height="${H-top-bot}" fill="transparent" class="hit"/></svg></div>`;
  el.innerHTML += s;
  const hit = el.querySelector(".hit"), xh = el.querySelector(".xh");
  hit.onmousemove = e => { const b = hit.getBoundingClientRect(), j = Math.max(0, Math.min(n-1, Math.round((e.clientX - b.left) / b.width * (n - 1))));
    xh.setAttribute("x1", x(j)); xh.setAttribute("x2", x(j)); xh.setAttribute("opacity", 1);
    showTip(e, `<b>${esc(fmt.at(j))}</b>` + series.map(r => `${esc(r.l)}: ${ok(r.path[j]) ? fmt.end(r.path[j]) : "–"}`).join("<br>")); };
  hit.onmouseleave = () => { xh.setAttribute("opacity", 0); hideTip(); };
}
const PCT = {lo: v => Math.floor(Math.min(-10, v) / 10) * 10, hi: v => Math.ceil(Math.max(10, v) / 10) * 10, zero: 0,
  ticks: (lo, hi) => { const st = (hi - lo) > 240 ? 50 : (hi - lo) > 120 ? 20 : 10, o = []; for (let t = 0; t >= lo; t -= st) o.unshift(t); for (let t = st; t <= hi; t += st) o.push(t); return o; },
  tick: t => t === 0 ? "0%" : (t > 0 ? "+" : "−") + Math.abs(t) + "%", end: v => pct(v)};

function viewTrack(){
  const kd = D.kinds[K], Q = kd.quarters || [], Y = kd.years || {}, ys = Object.keys(Y).sort(), steps = kd.steps || [];
  const done = Q.filter(q => q.n);
  $("#app").innerHTML = `<div class="toprow"><div><h1>Track record</h1><div class="muted">Buy candidates, bought at the close of the call day (entry, or the day a Watch turned Buy) and held a year, against the same money in the biotech index (XBI) over the same dates.</div></div></div>
   <div class="card" id="qt"><h4>Buy candidates vs the biotech index (XBI), by quarter of the call, last 3 years</h4>
     ${done.length ? `<div id="qchart"></div>` : `<p class="empty">No Buy candidates in the last 3 years.</p>`}</div>
   ${kd.top && kd.top.top.n ? `<div class="card" id="tpk"><h4>Top picks vs other Buy candidates, held a year</h4>
     <div class="tiles"><div class="hl"><b>${pct(kd.top.top.ret - kd.top.top.xbi)}</b><span>vs XBI, ${kd.top.top.n} Top picks (${kd.top.top.lost}% lost money)</span></div>
       <div><b>${pct(kd.top.other.ret - kd.top.other.xbi)}</b><span>vs XBI, ${kd.top.other.n} other Buy candidates (${kd.top.other.lost}% lost money)</span></div></div></div>` : ""}
   <div class="card" id="pf"><div class="toprow"><span></span>
     ${ys.length ? `<select id="py">${ys.map(y => `<option${y === ys[ys.length - 2] || (ys.length === 1) ? " selected" : ""}>${y}</option>`).join("")}</select>` : ""}</div><div id="pfb"></div></div>
   <div class="fnote">Each return capped at +500%. Total return: price change plus cash paid out per share; a company that stopped trading (bought out, delisted) counts at its last close; reverse splits are taken out of the price. Positions bought less than a year ago are valued at the latest close. No trading costs.</div>`;
  const tops = done.some(q => q.top != null);
  if (done.length > 1) lineChart($("#qchart"), [{l: "Buy candidates", col: "var(--deep)", path: done.map(q => q.buy)},
      ...(tops ? [{l: "Top picks", col: "var(--eblue)", dots: true, path: done.map(q => q.top)}] : []),
      {l: "Biotech index (XBI)", col: "var(--deep-tint)", path: done.map(q => q.xbi)}, {l: "Difference", col: "var(--cyan)", path: done.map(q => q.diff)}],
    done.length, done.map((q, i) => [i, q.q]), {...PCT, at: j => `Calls in ${done[j].q}: ${done[j].n} Buy candidates${done[j].ntop ? ` (${done[j].ntop} Top picks)` : ""}${done[j].open ? `, ${done[j].open} under a year` : ""}`});
  const xl = n => [0,90,180,270,365].map(d => [steps.indexOf(d) >= 0 ? steps.indexOf(d) : Math.round(d/365*(n-1)), d ? "day " + d : "bought"]).filter(([i]) => i < n);
  const draw = () => { const y = $("#py").value, v = Y[y], n = v.path.own.length, money = a => a.map(q => 10000 * (1 + q / 100));
    $("#pfb").innerHTML = `${v.open ? `<div class="fnote" style="margin:0 0 8px">${v.open} of them bought less than a year ago: valued at the latest close.</div>` : ""}`;
    const tp = (v.path.top || []).length ? [{l: `Top picks (${v.ntop})`, col: "var(--eblue)", path: money(v.path.top)}] : [];
    if (n > 1) lineChart($("#pfb"), [{l: `Buy candidates (${v.n})`, col: "var(--deep)", path: money(v.path.own)}, ...tp, {l: "Biotech index (XBI)", col: "var(--deep-tint)", path: money(v.path.xbi)}], n, xl(n),
      {lo: v => Math.floor(Math.min(10000, v) / 2000) * 2000, hi: v => Math.ceil(Math.max(10000, v) / 2000) * 2000, zero: 10000,
       ticks: (lo, hi) => { const st = (hi - lo) > 16000 ? 4000 : 2000, o = []; for (let t = lo; t <= hi; t += st) o.push(t); return o; },
       tick: t => "$" + (t / 1000) + "k", end: v => usd(v), at: j => `Day ${steps[j]}`}); };
  if (ys.length) { $("#py").onchange = draw; draw(); }
}

function median(a){ if (!a.length) return 0; const s = [...a].sort((x,y)=>x-y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m-1]+s[m]) / 2; }
function hash(s){ let h = 2166136261; for (const ch of s) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return ((h >>> 0) % 1000) / 1000; }

/* ------------------------------------------------------------------ owner login (the Fallen Biotech Screener is private) */
let OWNER = false;
function viewLogin(){
  const failed = /failed=1/.test(location.hash);
  $("#app").innerHTML = `<div class="toprow"><div><h1>Owner login</h1><div class="muted">The Fallen Biotech Screener is private.</div></div></div>
    <form class="login" method="post" action="/owner/login">
      <label for="pw">Password</label><input id="pw" name="password" type="password" autocomplete="current-password" required autofocus>
      ${failed ? `<div class="err">That password didn't work.</div>` : ""}
      <div class="more"><button type="submit">Log in</button></div></form>`;
}
function ownerLinks(){
  document.querySelectorAll(".kind button").forEach(b => b.hidden = !D.kinds[b.dataset.kind]);
  $("#owner").innerHTML = (FUNDS ? `<a id="fl" href="#/funds">Top biotech investors</a> · ` : "") + (OWNER ? `<a href="/owner/logout">Log out</a>` : `<a href="#/login">Owner login</a>`);
}

function route(){
  hideTip();
  let h = (location.hash || "#/").slice(2);
  if (h.startsWith("funds")) { document.querySelectorAll(".kind button,nav a").forEach(b => b.classList.remove("on"));
    $("#fl")?.classList.add("on");
    if (!FUNDS) { location.hash = "#/login"; return; }
    document.title = "Top biotech investors"; const c = h.split("/")[1];
    c ? viewFund(c) : viewFunds(); scrollTo(0, 0); return; }
  $("#fl")?.classList.remove("on");
  if (h.startsWith("login")) { document.querySelectorAll(".kind button,nav a").forEach(b => b.classList.remove("on")); viewLogin(); return; }
  if (!/^(crash|slide)(\/|$)/.test(h)) h = "crash/" + h;
  const [kind, ...rest] = h.split("/"), view = rest[0] || "screener";
  if (!D.kinds[kind]) { location.hash = "#/login"; return; }
  K = kind;
  document.querySelectorAll(".kind button").forEach(b => b.classList.toggle("on", b.dataset.kind === K));
  document.querySelectorAll("nav a").forEach(a => { a.href = `${base()}${a.dataset.nav === "screener" ? "" : "/" + a.dataset.nav}`;
    a.classList.toggle("on", a.dataset.nav === (["backtest", "track"].includes(view) ? view : "screener")); });
  document.title = KIND[K].label;
  if (view === "track") viewTrack();
  else viewTable(view === "backtest" ? "backtest" : "screener");
  scrollTo(0, 0);
}
fetch("data.json", {cache: "no-store"}).then(r => r.json()).then(async d => {
  D = d;
  for (const k of d.private || []) {                        // owner-only data: the Worker answers 401 without the owner cookie
    try { const r = await fetch(`private/${k}.json`, {cache: "no-store", credentials: "same-origin"});
      if (r.ok) { Object.assign(D.kinds, (await r.json()).kinds); OWNER = true; } } catch (e) {}
  }
  try { const r = await fetch("private/funds.json", {cache: "no-store", credentials: "same-origin"}); if (r.ok) { FUNDS = await r.json(); OWNER = true; } } catch (e) {}
  Object.values(D.kinds).forEach(k => k.items.sort((a,b) => b.date.localeCompare(a.date)));
  document.querySelectorAll(".kind button").forEach(b => b.onclick = () => { location.hash = `#/${b.dataset.kind}`; });
  ownerLinks();
  $("#foot").textContent = `Updated ${d.updated}. Data: SEC EDGAR (filings, XBRL, Form 4, 13F), FINRA short interest and prices via Massive, ClinicalTrials.gov, Twelve Data, Tiingo. Not investment advice.`;
  addEventListener("hashchange", route); route();
}).catch(() => $("#app").innerHTML = `<p class="empty">Could not load data.</p>`);

/* ------------------------------------------------------------------ top biotech investors (owner only: private/funds.json)
   Routes #/funds (accumulation + ranking) and #/funds/<cik> (portfolio). Data: pipeline/funds.py */
let FUNDS = null;
const p1 = (v, d = 0) => v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v * 100).toFixed(d)}%`;
const big = v => v == null ? "–" : v >= 1e9 ? `$${(v/1e9).toFixed(2)}B` : v >= 1e6 ? `$${(v/1e6).toFixed(0)}M` : `$${(v/1e3).toFixed(0)}K`;
const shs = v => v == null ? "–" : v >= 1e6 ? `${(v/1e6).toFixed(1)}M` : v >= 1e3 ? `${(v/1e3).toFixed(0)}K` : `${Math.round(v)}`;
const qlab = d => d ? `Q${Math.ceil(+d.slice(5,7) / 3)} ${d.slice(0,4)}` : "";
const sgn = v => v == null ? "" : v > 0 ? "up" : v < 0 ? "dn" : "";
function actCell(x){
  if (x.a === "new") return `<span class="act up">New</span> <span class="muted sm">${big(x.dv)}</span>`;
  if (x.a === "same" || x.chg == null) return `<span class="muted">No change</span>`;
  return `<span class="act ${x.a === "add" ? "up" : "dn"}">${x.a === "add" ? "↑" : "↓"} ${p1(x.chg)}</span> <span class="muted sm">${x.dv >= 0 ? "+" : "−"}${big(Math.abs(x.dv))}</span>`;
}
const ord = n => n === "H" ? "H" : n + (["th","st","nd","rd"][(n % 100 > 10 && n % 100 < 14) ? 0 : (n % 10 < 4 ? n % 10 : 0)] || "th");
const short = n => n.replace(/,?\s+(L\.?L\.?C\.?|L\.?P\.?|Inc\.?|Ltd\.?|LLC|LP)\.?$/i, "").replace(/,?\s+(L\.?L\.?C\.?|L\.?P\.?)\.?$/i, "")
  .replace(/\s+(Funds Management|Capital Management|Asset Management|Management Company|Management|Advisors|Advisers|Partners|Investments|Funds)$/i, "").replace(/,$/, "");
const FSORT = { intel: { k: "", d: 0 }, conc: { k: "", d: 0 } };   // sort column and direction per table (0 = default order)
const chg = v => v == null ? "" : Math.abs(v) < 0.0005 ? `<span class="muted">(0.0%)</span>` : `<span class="${sgn(v)}">(${v > 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(1)}%)</span>`;
const rtag = r => `<span class="tag ${r === "H" ? "rh" : r <= 5 ? "r" + r : ""}" title="${r === "H" ? "Honorary mention" : "Rank in the ranking table"}">${ord(r)}</span>`;
const fundTag = b => `<a href="#/funds/${b.cik}">${esc(short(b.f))}</a> ${rtag(b.r)}`;
function sorted(list, t){
  const S = FSORT[t], L = list.slice();
  if (S.d) L.sort((x, y) => S.d * ((y[S.k] ?? -9) - (x[S.k] ?? -9)));
  return L;
}
const priceCells = a => `<td class="r">${a.qpx ? "$" + a.qpx.toFixed(2) : "–"}</td><td class="r">${a.px ? "$" + a.px.toFixed(2) : "–"}</td><td class="r num ${sgn(a.since)}">${p1(a.since)}</td>`;
function intelRows(list){
  return sorted(list, "intel").map(a => `<tr><td><b>${esc(a.t || "–")}</b><div class="muted sm">${esc(a.n)}</div></td><td class="r num">${a.buyers}</td>
     <td class="sm">${(a.by || []).map(b => `<div>${fundTag(b)} <b>${(b.w*100).toFixed(1)}%</b> ${chg(b.dw)}${b.a === "new" ? ` <span class="muted">new</span>` : ""}</div>`).join("")}</td>
     ${priceCells(a)}</tr>`).join("") || `<tr><td colspan="6" class="empty">No stock was bought by two or more of these funds.</td></tr>`;
}
function concRows(groups){
  return groups.map(g => `<tr class="grp"><td colspan="7">${rtag(g.r)} <a href="#/funds/${g.cik}"><b>${esc(g.f)}</b></a>${g.scope === "biotech" ? ` <span class="muted sm">biotech holdings only</span>` : ""}</td></tr>` +
    sorted(g.rows, "conc").map(x => `<tr><td><b>${esc(x.t || "–")}</b><div class="muted sm">${esc(x.n)}</div></td>
     <td class="r"><b>${(x.w*100).toFixed(1)}%</b> ${x.a === "new" ? `<span class="up sm">new</span> ` : ""}<div class="sm">${chg(x.dw)}</div></td>
     <td class="r"><span class="num ${sgn(x.pl)}">${p1(x.pl)}</span><div class="muted sm">${x.cost ? "cost $" + x.cost.toFixed(2) : ""}</div></td>
     <td class="sm">${x.also.length ? x.also.map(o => `<div>${fundTag(o)} ${(o.w*100).toFixed(1)}%</div>`).join("") : `<span class="muted">–</span>`}</td>
     ${priceCells(x)}</tr>`).join("")).join("") || `<tr><td colspan="7" class="empty">No position above 2.5% of a portfolio.</td></tr>`;
}
const sortHead = (t, k, label) => { const S = FSORT[t]; return `<th class="r sortable" data-t="${t}" data-k="${k}" title="Click to sort">${label} ${S.k === k ? (S.d === 1 ? "▼" : "▲") : "⇅"}</th>`; };
function viewFunds(){
  const F = FUNDS, b = F.bench, X = b.XBI, S = b.SPY, H = F.honorary || [], nf = F.n_filed || { funds: F.funds.length, of: F.funds.length };
  const filed = nf.funds < nf.of ? ` <span class="muted sm">${nf.funds} of ${nf.of} ranked funds have filed so far</span>` : "";
  $("#app").innerHTML = `
  <div class="toprow"><div><h1>Top biotech investors</h1></div></div>
  <section class="card"><h4>Accumulated this quarter (${qlab(F.period)})${filed}</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th><th class="r">Funds buying</th><th>Fund, rank, allocation (change this quarter)</th><th class="r">Quarter-end price</th><th class="r">Latest</th>${sortHead("intel", "since", "Since quarter end")}</tr></thead>
   <tbody id="intel">${intelRows(F.intel)}</tbody></table></div></section>
  <section class="card"><h4>Top concentrated positions (${qlab(F.period)})${filed}</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th><th class="r">Allocation (change this quarter)</th>${sortHead("conc", "pl", "Their est. P&L")}<th>Also owned by</th><th class="r">Quarter-end price</th><th class="r">Latest</th>${sortHead("conc", "since", "Since quarter end")}</tr></thead>
   <tbody id="conc">${concRows(F.conc || [])}</tbody></table></div></section>
  <section class="card"><h4>Ranking</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th class="r">#</th><th>Fund</th><th class="r">5-Year Return (allocation-weighted)</th><th class="r">Per Year</th><th class="r">Vs XBI</th><th class="r">Years Ahead of XBI</th><th class="r">3-Year, Per Year</th><th class="r">Equal-Weight 5y, Per Year</th><th class="r">Last Quarter</th><th class="r">Est. P&L on Current Holdings</th><th class="r">Holdings Priced</th><th class="r">13F Value</th><th class="r">Holdings</th></tr></thead>
   <tbody>${F.funds.map(f => `<tr class="go" data-cik="${f.cik}"><td class="r">${rtag(f.rank)}</td><td><b>${esc(f.name)}</b>${f.manager ? `<div class="muted sm">${esc(f.manager)}</div>` : ""}</td>
     <td class="r num up">${p1(f.c5)}</td><td class="r">${p1(f.a5,1)}</td><td class="r">${p1(f.a5 - X.a5,1).replace("%"," pts")}</td>
     <td class="r" title="${esc(f.blocks.map((v,i) => `Year ${i+1}: ${p1(v)} (XBI ${p1(X.blocks[i])})`).join("\n"))}">${f.beat} of 5</td>
     <td class="r">${p1(f.a3,1)}</td><td class="r">${p1(f.e5,1)}</td><td class="r ${sgn(f.lastq)}">${p1(f.lastq,1)}</td><td class="r num ${sgn(f.pf.pl)}">${p1(f.pf.pl,1)}</td>
     <td class="r" title="Median share of the top-20 positions with a price, over the 20 quarters">${f.coverage != null ? Math.round(f.coverage * 100) + "%" : "–"}</td><td class="r">${big(f.pf.value)}</td><td class="r">${f.pf.n}</td></tr>`).join("")}</tbody></table></div></section>
  ${H.length ? `<section class="card"><h4>Honorary mentions</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th class="r">#</th><th>Fund</th><th class="r">5-Year, Per Year</th><th class="r">Vs XBI</th><th class="r">3-Year, Per Year</th><th class="r">Record in Window, Per Year</th><th class="r">Last Quarter</th><th class="r">Est. P&L on Current Holdings</th><th class="r">13F Value</th><th class="r">Holdings</th></tr></thead>
   <tbody>${H.map(f => `<tr class="go" data-cik="${f.cik}"><td class="r">${rtag("H")}</td><td><b>${esc(f.name)}</b>${f.manager ? `<div class="muted sm">${esc(f.manager)}</div>` : ""}</td>
     <td class="r">${p1(f.a5,1)}</td><td class="r">${f.a5 == null ? "–" : p1(f.a5 - X.a5,1).replace("%"," pts")}</td><td class="r">${p1(f.a3,1)}</td>
     <td class="r">${p1(f.as,1)}${f.since ? `<div class="muted sm">since ${esc(qlab(f.since))}</div>` : ""}</td><td class="r ${sgn(f.lastq)}">${p1(f.lastq,1)}</td><td class="r num ${sgn(f.pf.pl)}">${p1(f.pf.pl,1)}</td><td class="r">${big(f.pf.value)}</td><td class="r">${f.pf.n}</td></tr>`).join("")}</tbody></table></div></section>` : ""}`;
  document.querySelectorAll("tr.go").forEach(r => r.onclick = () => { location.hash = `#/funds/${r.dataset.cik}`; });
  document.querySelectorAll("th[data-t]").forEach(th => th.onclick = () => {
    const t = th.dataset.t, k = th.dataset.k, S = FSORT[t];
    S.d = S.k === k && S.d === 1 ? -1 : 1; S.k = k;
    viewFunds();
  });
}
function viewFund(cik){
  const f = FUNDS.funds.find(x => x.cik === cik) || (FUNDS.honorary || []).find(x => x.cik === cik);
  if (!f) { location.hash = "#/funds"; return; }
  const pf = f.pf, X = FUNDS.bench.XBI;
  let n = 25;
  const draw = () => {
    $("#hold").innerHTML = pf.rows.slice(0, n).map(x => `<tr><td><b>${esc(x.t || "–")}</b><div class="muted sm">${esc(x.n)}</div></td>
      <td class="r"><span class="num">${(x.w*100).toFixed(2)}%</span><div class="wbar"><i style="width:${Math.min(100, x.w / pf.rows[0].w * 100)}%"></i></div></td>
      <td>${actCell(x)}</td><td class="r">${shs(x.sh)}</td><td class="r">${big(x.v)}</td>
      <td class="r" title="Shares added each quarter priced at that quarter's average close; sales leave the average unchanged. Held since ${esc(qlab(x.first))}${x.early ? " (already held at the fund's first 13F: cost from then)" : ""}${x.chk ? ". The 13F's price for this position differs from the market price: reporting error in the filing" : ""}">${x.cost ? "$" + x.cost.toFixed(2) : "–"}${x.early ? "*" : ""} <span class="num ${sgn(x.pl)}">${p1(x.pl, 1)}</span>${x.chk ? ` <span class="dn" title="13F price differs from the market price">!</span>` : ""}</td>
      <td class="r">${x.px ? "$" + x.px.toFixed(2) : "–"}</td><td class="r ${sgn(x.since)}">${p1(x.since, 1)}</td></tr>`).join("");
    $("#hm").innerHTML = pf.rows.length > n ? `<button id="hb">Show all ${pf.rows.length}</button>` : "";
    if (pf.rows.length > n) $("#hb").onclick = () => { n = pf.rows.length; draw(); };
  };
  $("#app").innerHTML = `
  <div class="toprow"><div><div class="sm"><a href="#/funds">← Top biotech investors</a></div><h1>${esc(f.name)}</h1>
   <div class="muted">${f.manager ? esc(f.manager) + " · " : ""}${f.rank === "H" ? "Honorary mention" : "Rank " + f.rank} · ${qlab(pf.period)} 13F filed ${esc(pf.filed)} · ${big(pf.value)} in ${pf.n} US positions</div></div></div>
  <div class="tiles">${f.a5 != null ? `<div class="hl"><b>${p1(f.c5)}</b><span>5-year return (${p1(f.a5,1)}/yr)</span></div><div><b>${p1(f.a5 - X.a5,1).replace("%","")}</b><span>points a year ahead of XBI</span></div>
   <div><b>${f.beat} of 5</b><span>years ahead of XBI</span></div>` : `<div class="hl"><b>${p1(f.cs)}</b><span>since ${esc(qlab(f.since))} (${p1(f.as,1)}/yr)</span></div>`}<div><b>${p1(f.a3,1)}</b><span>3-year return per year</span></div></div>
  <section class="card"><h4>Holdings, ${qlab(pf.period)}</h4><div class="metric">By share of the portfolio. Activity vs ${qlab(pf.prev)}. P&L = latest close vs estimated average cost (each quarter's purchases at that quarter's average price). * = already held at the fund's first 13F (${qlab(pf.first13f)}): cost from then. ! = the filing's price differs from the market.</div>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th><th class="r">% of Portfolio</th><th>Latest Activity</th><th class="r">Shares</th><th class="r">Value at Quarter End</th><th class="r">Est. Cost & P&L</th><th class="r">Latest Price</th><th class="r">Since Quarter End</th></tr></thead>
   <tbody id="hold"></tbody></table></div><div class="more" id="hm"></div></section>
  ${pf.sold.length ? `<section class="card"><h4>Sold out in ${qlab(pf.period)}</h4><div class="metric">${pf.sold.map(s => `<b>${esc(s.t || s.n)}</b> <span class="muted">${big(s.v)}</span>`).join(" · ")}</div></section>` : ""}
  <div class="fnote">From the fund's 13F filings (SEC): US long positions, options left out, filed up to 45 days after the quarter. Costs are estimates.</div>`;
  draw();
}
