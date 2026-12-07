/* Fund tracker: top sector investors by 13F (tabs = books). Routes #/<book> and #/<book>/<cik>.
   Data: data/<book>.json built by crash-triage pipeline/funds.py (FUNDS_BOOK=<book>); whole site behind the owner login. */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const TITLE = { biotech: "Top biotech investors", resources: "Top mining & materials investors", energy: "Top energy investors",
  financials: "Top financials & fintech investors", tech: "Top tech & AI investors", special: "Top special-situations investors", generalist: "Top generalist investors" };
const DATA = {};
let BOOK = "biotech", FUNDS = null;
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
const fundTag = b => `<a href="#/${BOOK}/${b.cik}">${esc(short(b.f))}</a> ${rtag(b.r)}`;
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
  return groups.map(g => `<tr class="grp"><td colspan="7">${rtag(g.r)} <a href="#/${BOOK}/${g.cik}"><b>${esc(g.f)}</b></a>${g.scope ? ` <span class="muted sm">${esc(g.scope)} holdings only</span>` : ""}</td></tr>` +
    sorted(g.rows, "conc").map(x => `<tr><td><b>${esc(x.t || "–")}</b><div class="muted sm">${esc(x.n)}</div></td>
     <td class="r"><b>${(x.w*100).toFixed(1)}%</b> ${x.a === "new" ? `<span class="up sm">new</span> ` : ""}<div class="sm">${chg(x.dw)}</div></td>
     <td class="r"><span class="num ${sgn(x.pl)}">${p1(x.pl)}</span><div class="muted sm">${x.cost ? "cost $" + x.cost.toFixed(2) : ""}</div></td>
     <td class="sm">${x.also.length ? x.also.map(o => `<div>${fundTag(o)} ${(o.w*100).toFixed(1)}%</div>`).join("") : `<span class="muted">–</span>`}</td>
     ${priceCells(x)}</tr>`).join("")).join("") || `<tr><td colspan="7" class="empty">No position above 2.5% of a portfolio.</td></tr>`;
}
const sortHead = (t, k, label) => { const S = FSORT[t]; return `<th class="r sortable" data-t="${t}" data-k="${k}" title="Click to sort">${label} ${S.k === k ? (S.d === 1 ? "▼" : "▲") : "⇅"}</th>`; };
function viewFunds(){
  const F = FUNDS, b = F.bench, X = b[F.bench_name], S = b.SPY, XN = F.bench_name, H = F.honorary || [], nf = F.n_filed || { funds: F.funds.length, of: F.funds.length };
  const filed = nf.funds < nf.of ? ` <span class="muted sm">${nf.funds} of ${nf.of} ranked funds have filed so far</span>` : "";
  $("#app").innerHTML = `
  <div class="toprow"><div><h1>${esc(TITLE[BOOK])}</h1></div></div>
  <section class="card"><h4>Accumulated this quarter (${qlab(F.period)})${filed}</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th><th class="r">Funds buying</th><th>Fund, rank, allocation (change this quarter)</th><th class="r">Quarter-end price</th><th class="r">Latest</th>${sortHead("intel", "since", "Since quarter end")}</tr></thead>
   <tbody id="intel">${intelRows(F.intel)}</tbody></table></div></section>
  <section class="card"><h4>Top concentrated positions (${qlab(F.period)})${filed}</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th><th class="r">Allocation (change this quarter)</th>${sortHead("conc", "pl", "Their est. P&L")}<th>Also owned by</th><th class="r">Quarter-end price</th><th class="r">Latest</th>${sortHead("conc", "since", "Since quarter end")}</tr></thead>
   <tbody id="conc">${concRows(F.conc || [])}</tbody></table></div></section>
  <section class="card"><h4>Ranking</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th class="r">#</th><th>Fund</th><th class="r">5-Year Return (allocation-weighted)</th><th class="r">Per Year</th><th class="r">Vs ${XN}</th><th class="r">Years Ahead of ${XN}</th><th class="r">3-Year, Per Year</th><th class="r">Equal-Weight 5y, Per Year</th><th class="r">Last Quarter</th><th class="r">Est. P&L on Current Holdings</th><th class="r">Holdings Priced</th><th class="r">13F Value</th><th class="r">Holdings</th></tr></thead>
   <tbody>${F.funds.map(f => `<tr class="go" data-cik="${f.cik}"><td class="r">${rtag(f.rank)}</td><td><b>${esc(f.name)}</b>${f.manager ? `<div class="muted sm">${esc(f.manager)}</div>` : ""}</td>
     <td class="r num up">${p1(f.c5)}</td><td class="r">${p1(f.a5,1)}</td><td class="r">${p1(f.a5 - X.a5,1).replace("%"," pts")}</td>
     <td class="r" title="${esc(f.blocks.map((v,i) => `Year ${i+1}: ${p1(v)} (${XN} ${p1(X.blocks[i])})`).join("\n"))}">${f.beat} of 5</td>
     <td class="r">${p1(f.a3,1)}</td><td class="r">${p1(f.e5,1)}</td><td class="r ${sgn(f.lastq)}">${p1(f.lastq,1)}</td><td class="r num ${sgn(f.pf.pl)}">${p1(f.pf.pl,1)}</td>
     <td class="r" title="Median share of the top-20 positions with a price, over the 20 quarters">${f.coverage != null ? Math.round(f.coverage * 100) + "%" : "–"}</td><td class="r">${big(f.pf.value)}</td><td class="r">${f.pf.n}</td></tr>`).join("")}</tbody></table></div></section>
  ${H.length ? `<section class="card"><h4>Honorary mentions</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th class="r">#</th><th>Fund</th><th class="r">5-Year, Per Year</th><th class="r">Vs ${XN}</th><th class="r">3-Year, Per Year</th><th class="r">Record in Window, Per Year</th><th class="r">Last Quarter</th><th class="r">Est. P&L on Current Holdings</th><th class="r">13F Value</th><th class="r">Holdings</th></tr></thead>
   <tbody>${H.map(f => `<tr class="go" data-cik="${f.cik}"><td class="r">${rtag("H")}</td><td><b>${esc(f.name)}</b>${f.manager ? `<div class="muted sm">${esc(f.manager)}</div>` : ""}</td>
     <td class="r">${p1(f.a5,1)}</td><td class="r">${f.a5 == null ? "–" : p1(f.a5 - X.a5,1).replace("%"," pts")}</td><td class="r">${p1(f.a3,1)}</td>
     <td class="r">${p1(f.as,1)}${f.since ? `<div class="muted sm">since ${esc(qlab(f.since))}</div>` : ""}</td><td class="r ${sgn(f.lastq)}">${p1(f.lastq,1)}</td><td class="r num ${sgn(f.pf.pl)}">${p1(f.pf.pl,1)}</td><td class="r">${big(f.pf.value)}</td><td class="r">${f.pf.n}</td></tr>`).join("")}</tbody></table></div></section>` : ""}`;
  document.querySelectorAll("tr.go").forEach(r => r.onclick = () => { location.hash = `#/${BOOK}/${r.dataset.cik}`; });
  document.querySelectorAll("th[data-t]").forEach(th => th.onclick = () => {
    const t = th.dataset.t, k = th.dataset.k, S = FSORT[t];
    S.d = S.k === k && S.d === 1 ? -1 : 1; S.k = k;
    viewFunds();
  });
}
function viewFund(cik){
  const f = FUNDS.funds.find(x => x.cik === cik) || (FUNDS.honorary || []).find(x => x.cik === cik);
  if (!f) { location.hash = `#/${BOOK}`; return; }
  const pf = f.pf, X = FUNDS.bench[FUNDS.bench_name], XN = FUNDS.bench_name;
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
  <div class="toprow"><div><div class="sm"><a href="#/${BOOK}">← ${esc(TITLE[BOOK])}</a></div><h1>${esc(f.name)}</h1>
   <div class="muted">${f.manager ? esc(f.manager) + " · " : ""}${f.rank === "H" ? "Honorary mention" : "Rank " + f.rank} · ${qlab(pf.period)} 13F filed ${esc(pf.filed)} · ${big(pf.value)} in ${pf.n} US positions</div></div></div>
  <div class="tiles">${f.a5 != null ? `<div class="hl"><b>${p1(f.c5)}</b><span>5-year return (${p1(f.a5,1)}/yr)</span></div><div><b>${p1(f.a5 - X.a5,1).replace("%","")}</b><span>points a year ahead of ${XN}</span></div>
   <div><b>${f.beat} of 5</b><span>years ahead of ${XN}</span></div>` : `<div class="hl"><b>${p1(f.cs)}</b><span>since ${esc(qlab(f.since))} (${p1(f.as,1)}/yr)</span></div>`}<div><b>${p1(f.a3,1)}</b><span>3-year return per year</span></div></div>
  <section class="card"><h4>Holdings, ${qlab(pf.period)}</h4><div class="metric">By share of the portfolio. Activity vs ${qlab(pf.prev)}. P&L = latest close vs estimated average cost (each quarter's purchases at that quarter's average price). * = already held at the fund's first 13F (${qlab(pf.first13f)}): cost from then. ! = the filing's price differs from the market.</div>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th><th class="r">% of Portfolio</th><th>Latest Activity</th><th class="r">Shares</th><th class="r">Value at Quarter End</th><th class="r">Est. Cost & P&L</th><th class="r">Latest Price</th><th class="r">Since Quarter End</th></tr></thead>
   <tbody id="hold"></tbody></table></div><div class="more" id="hm"></div></section>
  ${pf.sold.length ? `<section class="card"><h4>Sold out in ${qlab(pf.period)}</h4><div class="metric">${pf.sold.map(s => `<b>${esc(s.t || s.n)}</b> <span class="muted">${big(s.v)}</span>`).join(" · ")}</div></section>` : ""}
  <div class="fnote">From the fund's 13F filings (SEC): US long positions, options left out, filed up to 45 days after the quarter. Costs are estimates.</div>`;
  draw();
}

function route(){
  const h = (location.hash || "#/").slice(2).split("/");
  BOOK = TITLE[h[0]] ? h[0] : "biotech";
  FUNDS = DATA[BOOK];
  if (FUNDS && !FUNDS.bench_name) FUNDS.bench_name = "XBI";          // files built before books existed
  document.querySelectorAll("nav a[data-book]").forEach(a => a.classList.toggle("on", a.dataset.book === BOOK));
  document.title = TITLE[BOOK];
  if (!FUNDS) { $("#app").innerHTML = `<p class="empty">Could not load the data.</p>`; return; }
  if (FUNDS.pending || !FUNDS.funds || (!FUNDS.funds.length && !(FUNDS.honorary || []).length && !(FUNDS.others || []).length)) {
    $("#app").innerHTML = `<div class="toprow"><div><h1>${esc(TITLE[BOOK])}</h1><div class="muted">Being built: the funds' 13F filings and prices are still loading (updated ${esc(FUNDS.updated || "")}). Check back after the next daily update.</div></div></div>`;
    return;
  }
  h[1] ? viewFund(h[1]) : viewFunds();
  scrollTo(0, 0);
}
Promise.all(Object.keys(TITLE).map(b => fetch(`data/${b}.json`, {cache: "no-store", credentials: "same-origin"})
  .then(r => r.ok ? r.json() : null).then(j => { DATA[b] = j; }).catch(() => {}))).then(() => {
  const u = Object.values(DATA).filter(Boolean).map(d => d.updated).filter(Boolean).sort().pop();
  $("#foot").textContent = `Updated ${u || "–"}. Data: SEC EDGAR 13F filings, OpenFIGI, Twelve Data, Massive. Fund lists chosen with WRDS (13F and CRSP). Descriptive only, not investment advice.`;
  addEventListener("hashchange", route); route();
});
