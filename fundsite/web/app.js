/* Fund tracker: top sector investors by 13F (tabs = books). Routes #/<book> and #/<book>/<cik>.
   Data: data/<book>.json built by crash-triage pipeline/funds.py (FUNDS_BOOK=<book>); whole site behind the owner login. */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const TITLE = { biotech: "Biotech funds", resources: "Mining & materials funds", energy: "Energy funds",
  financials: "Financials & fintech funds", tech: "Tech & AI funds", special: "Special-situations funds", generalist: "Generalist funds" };
const DATA = {};
let BOOK = "biotech", FUNDS = null;
const p1 = (v, d = 0) => v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v * 100).toFixed(d)}%`;
const big = v => v == null ? "–" : v >= 1e9 ? `$${(v/1e9).toFixed(2)}B` : v >= 1e6 ? `$${(v/1e6).toFixed(0)}M` : `$${(v/1e3).toFixed(0)}K`;
const shs = v => v == null ? "–" : v >= 1e6 ? `${(v/1e6).toFixed(1)}M` : v >= 1e3 ? `${(v/1e3).toFixed(0)}K` : `${Math.round(v)}`;
const qlab = d => d ? `Q${Math.ceil(+d.slice(5,7) / 3)} ${d.slice(0,4)}` : "";
const sgn = v => v == null ? "" : v > 0 ? "up" : v < 0 ? "dn" : "";
const pct = v => v == null ? "–" : Math.floor(v * 100 + 1e-9) + "%";            // coverage: rounded down, never flattered
const pts = (v, d = 1) => p1(v, d).replace("%", " pts");
// "Bought after filing": the same top 20 from the day each 13F became public, against the sector fund over the same dates
function afterCell(f, X, XN, minCov){
  const a = f.after;
  if (!a || a.af == null || a.bf == null) return `<td class="r muted" title="Not available: a filing date or a daily price is missing for one of the 20 quarters">–</td>`;
  const low = a.cov < minCov;
  const tip = `Same top 20, bought at the first close after each 13F was filed (about ${Math.round(a.lag)} days after the quarter end) and held until the next filing: ${p1(a.af,1)} a year, ${XN} ${p1(a.bf,1)} over the same dates (${a.from} to ${a.to}). The same holdings counted from the quarter ends: ${a.qf == null ? "–" : pts(a.qf - X.a5)} ahead. Holdings with a daily price only: ${pct(a.cov)} of the top-20 value in the weakest quarter${low ? " (below " + pct(minCov) + ": read with care)" : ""}.`;
  return `<td class="r${low ? " muted" : ""}" title="${esc(tip)}"><span class="${low ? "" : sgn(a.af - a.bf)}">${pts(a.af - a.bf)}</span>${low ? "*" : ""}</td>`;
}
function actCell(x){
  if (x.a === "new") return `<span class="act up">New</span> <span class="muted sm">${big(x.dv)}</span>`;
  if (x.a === "same" || x.chg == null) return `<span class="muted">No change</span>`;
  return `<span class="act ${x.a === "add" ? "up" : "dn"}">${x.a === "add" ? "↑" : "↓"} ${p1(x.chg)}</span> <span class="muted sm">${x.dv >= 0 ? "+" : "−"}${big(Math.abs(x.dv))}</span>`;
}
const short = n => n.replace(/,?\s+(L\.?L\.?C\.?|L\.?P\.?|Inc\.?|Ltd\.?|LLC|LP)\.?$/i, "").replace(/,?\s+(L\.?L\.?C\.?|L\.?P\.?)\.?$/i, "")
  .replace(/\s+(Funds Management|Capital Management|Asset Management|Management Company|Management|Advisors|Advisers|Partners|Investments|Funds)$/i, "").replace(/,$/, "");
const FSORT = { buys: { k: "", d: 0 }, sells: { k: "", d: 0 }, conc: { k: "", d: 0 } };   // sort column and direction per table (0 = default order)
const chg = v => v == null ? "" : Math.abs(v) < 0.0005 ? `<span class="muted">(0.0%)</span>` : `<span class="${sgn(v)}">(${v > 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(1)}%)</span>`;
const fundTag = b => `<a href="#/${BOOK}/${b.cik}">${esc(short(b.f))}</a>`;
const pc1 = v => v == null ? "–" : (v * 100).toFixed(1) + "%";
function sorted(list, t){
  const S = FSORT[t], L = list.slice();
  if (S.d) L.sort((x, y) => S.d * ((y[S.k] ?? -9) - (x[S.k] ?? -9)));
  return L;
}
const priceCells = a => `<td class="r">${a.qpx ? "$" + a.qpx.toFixed(2) : "–"}</td><td class="r">${a.px ? "$" + a.px.toFixed(2) : "–"}</td><td class="r num ${sgn(a.since)}">${p1(a.since)}</td>`;
const stockCell = a => `<td><b>${esc(a.t || "–")}</b><div class="muted sm">${esc(a.n)}</div></td>`;
function buyRows(list){
  return sorted(list, "buys").map(a => `<tr>${stockCell(a)}<td class="r num">${pc1(a.pts)}</td>
     <td class="sm">${a.by.map(b => `<div>${fundTag(b)} <b>${pc1(b.pts)}</b> <span class="muted">${b.a === "new" ? "new position" : "added"}, now ${pc1(b.w)} of the book${b.own != null ? `, owns ${pc1(b.own)} of the company` : ""}</span>${b.late ? ` <span class="dn" title="Disclosed late, in an amendment filed ${esc(b.late)}">late</span>` : ""}</div>`).join("")}</td>
     <td class="sm">${a.offer ? `<div title="A priced share sale by the company in the quarter: the fund may have bought in the offering, not in the market">Offering at $${(+a.offer.price).toFixed(2)} (${esc(a.offer.filed)})</div>` : ""}${a.held != null ? `<div title="All listed funds together, shares at the quarter end against shares outstanding">Listed funds own ${pc1(a.held)}</div>` : ""}</td>
     ${priceCells(a)}</tr>`).join("") || `<tr><td colspan="7" class="empty">No conviction buy this quarter.</td></tr>`;
}
function sellRows(list){
  return sorted(list, "sells").map(a => `<tr>${stockCell(a)}<td class="r num">${pc1(a.pts)}</td>
     <td class="sm">${a.by.map(b => `<div>${fundTag(b)} <b>${pc1(b.pts)}</b> <span class="muted">${b.a === "exit" ? "sold out" : `cut, now ${pc1(b.w)} of the book`}</span></div>`).join("")}</td>
     ${priceCells(a)}</tr>`).join("") || `<tr><td colspan="6" class="empty">No large sale this quarter.</td></tr>`;
}
function concRows(groups){
  return groups.map(g => `<tr class="grp"><td colspan="7"><a href="#/${BOOK}/${g.cik}"><b>${esc(g.f)}</b></a>${g.honorary ? ` <span class="muted sm">honorary mention</span>` : ""}${g.scope ? ` <span class="muted sm">${esc(g.scope)} holdings only</span>` : ""}</td></tr>` +
    sorted(g.rows, "conc").map(x => `<tr>${stockCell(x)}
     <td class="r"><b>${(x.w*100).toFixed(1)}%</b> ${x.a === "new" ? `<span class="up sm">new</span> ` : ""}${x.late ? `<span class="dn sm" title="Disclosed late, in an amendment filed ${esc(x.late)}">late</span> ` : ""}<div class="sm">${chg(x.dw)}</div></td>
     <td class="r"><span class="num ${sgn(x.pl)}">${p1(x.pl)}</span><div class="muted sm">${x.cost ? "cost $" + x.cost.toFixed(2) : ""}</div></td>
     <td class="sm">${x.also.length ? x.also.map(o => `<div>${fundTag(o)} ${(o.w*100).toFixed(1)}%</div>`).join("") : `<span class="muted">–</span>`}</td>
     ${priceCells(x)}</tr>`).join("")).join("") || `<tr><td colspan="7" class="empty">No position above 2.5% of a portfolio.</td></tr>`;
}
const sortHead = (t, k, label) => { const S = FSORT[t]; return `<th class="r sortable" data-t="${t}" data-k="${k}" title="Click to sort">${label} ${S.k === k ? (S.d === 1 ? "▼" : "▲") : "⇅"}</th>`; };
function healthLine(F){
  const h = F.health;
  if (!h) return "";
  return `<div class="muted sm">Prices to ${esc(h.prices_to)} · 13F filings checked ${esc(h.filings_checked)} · returns to ${qlab(h.last_q)}${h.priced_last_q != null ? `, ${pct(h.priced_last_q)} of the shown funds' top-20 value priced in that quarter (median)` : ""}${h.waiting > 0.005 ? ` · ${pct(h.waiting)} of the next quarter's prices still loading` : ""} · updated ${esc(F.updated)}</div>`;
}
function luckCell(f){
  if (f.luck == null) return `<td class="r muted">–</td>`;
  const tip = `A fund with no skill whose quarterly returns swing around ${FUNDS.bench_name} as much as this one's (tracking error ${pct(f.te)} a year) passes this filter in ${pct(f.luck)} of simulations. The higher the number, the less the filter says about skill.`;
  return `<td class="r" title="${esc(tip)}">${pct(f.luck)}</td>`;
}
function viewFunds(){
  const F = FUNDS, b = F.bench, X = b[F.bench_name], XN = F.bench_name, H = F.honorary || [], nf = F.n_filed || { funds: F.funds.length, of: F.funds.length };
  const MC = (F.rule || {}).min_cov || 0.8, UR = F.unranked || [], AP = F.apart || [], L = F.luck, ranked = F.ranked !== false;
  const R = F.rule || {}, peer = R.peer || [8, 0.4, 0.2], buy = R.buy || [0.02, 0.01], sell = R.sell || [0.02, 0.01];
  const filed = nf.funds < nf.of ? ` <span class="muted sm">${nf.funds} of ${nf.of} listed funds have filed so far</span>` : "";
  const fundsTable = ranked ? `<section class="card"><h4>Funds ahead of ${XN === "SPY" ? "SPY" : XN + " and SPY"} over 5 years</h4>
   <div class="metric">Each 13F's top 20, held to the next quarter end. Listed when ahead of ${XN === "SPY" ? "SPY" : XN + " and SPY"} over 5 years and of ${XN} in 3 of the 5 years, with ${pct(MC)} or more of the top-20 value priced in every quarter, and when the top 20 is a spread of stock picks (at least ${peer[0]} positions, none above ${pct(peer[1])} of the top 20, under ${pct(peer[2])} of the 13F in funds and ETFs). Ordered by 5-year return, not ranked: ${L ? `${L.ahead} of ${L.funds} funds with a 5-year record are ahead; with no skill at all, about ${L.expected.toFixed(1)} would be (each fund's luck odds added up). The candidate funds were chosen for having beaten the market in these same years.` : "the filter cannot tell skill from luck."} <b>Luck odds</b>: how often a fund with no skill and the same swings passes the filter. <b>Bought after filing</b>: the same holdings from the day each 13F became public, about 45 days later (* = daily prices for under ${pct(MC)} of the top 20 in a quarter).${UR.length ? `<br><span class="muted">Not listed, too much of the top 20 unpriced: ${UR.map(u => `${esc(short(u.name))} (${pct(u.cov_min)} priced in ${qlab(u.cov_minq)})`).join(", ")}.</span>` : ""}${AP.length ? `<br><span class="muted">Not listed, not a spread of stock picks: ${AP.map(u => `${esc(short(u.name))} (${esc(u.why)}; ${p1(u.a5,1)} a year)`).join(", ")}.</span>` : ""}</div>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Fund</th><th class="r">5-Year Return (allocation-weighted)</th><th class="r">Per Year</th><th class="r">Vs ${XN}</th><th class="r" title="How often a fund with no skill and this fund's swings around ${XN} passes the same filter">Luck Odds</th><th class="r" title="The same top 20 bought at the first close after each 13F was filed; lead over ${XN} over the same dates. * = daily prices cover under ${pct(MC)} of the top 20 in a quarter">Bought After Filing, Vs ${XN}</th><th class="r">Years Ahead of ${XN}</th><th class="r">3-Year, Per Year</th><th class="r">Equal-Weight 5y, Per Year</th><th class="r">Last Quarter</th><th class="r">Est. P&L on Current Holdings</th><th class="r">Holdings Priced</th><th class="r">13F Value</th><th class="r">Holdings</th></tr></thead>
   <tbody>${F.funds.map(f => `<tr class="go" data-cik="${f.cik}"><td><b>${esc(f.name)}</b>${f.manager ? `<div class="muted sm">${esc(f.manager)}</div>` : ""}</td>
     <td class="r num ${sgn(f.c5)}">${p1(f.c5)}</td><td class="r">${p1(f.a5,1)}</td><td class="r">${pts(f.a5 - X.a5)}</td>${luckCell(f)}${afterCell(f, X, XN, MC)}
     <td class="r" title="${esc((f.blocks || []).map((v,i) => `Year ${i+1}: ${p1(v)} (${XN} ${p1(X.blocks[i])})`).join("\n"))}">${f.beat} of 5</td>
     <td class="r">${p1(f.a3,1)}</td><td class="r">${p1(f.e5,1)}</td><td class="r ${sgn(f.lastq)}">${p1(f.lastq,1)}</td><td class="r num ${sgn(f.pf.pl)}">${p1(f.pf.pl,1)}</td>
     <td class="r" title="Share of the top-20 value with a price: median of the 20 quarters${f.cov_min != null ? ", and the weakest quarter (" + qlab(f.cov_minq) + ")" : ""}.${f.cov_fil != null ? " Priced from the funds' own filings where no daily price exists: " + (f.cov_fil * 100).toFixed(0) + "% on average." : ""}">${pct(f.coverage)}${f.cov_min != null && f.cov_min < 0.995 ? `<div class="muted sm">low ${pct(f.cov_min)}</div>` : ""}</td><td class="r">${big(f.pf.value)}</td><td class="r">${f.pf.n}</td></tr>`).join("") || `<tr><td colspan="14" class="empty">No fund passes the filter.</td></tr>`}</tbody></table></div></section>`
  : `<section class="card"><h4>Funds tracked</h4>
   <div class="metric">Activist, distressed, merger and event-driven funds, by 13F value. Not ranked: for these funds the 13F long list is a small and often hedged part of the book, so a copied top-20 return is not their record. Read this tab for what they hold, buy and sell.</div>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Fund</th><th class="r">13F Value</th><th class="r">Holdings</th><th>Largest Holdings</th><th class="r">Latest 13F</th></tr></thead>
   <tbody>${F.funds.map(f => `<tr class="go" data-cik="${f.cik}"><td><b>${esc(f.name)}</b>${f.manager ? `<div class="muted sm">${esc(f.manager)}</div>` : ""}</td><td class="r">${big(f.pf.value)}</td><td class="r">${f.pf.n}</td>
     <td class="sm">${f.pf.rows.slice(0, 3).map(x => `${esc(x.t || x.n)} <span class="muted">${pc1(x.w)}</span>`).join(" · ")}</td><td class="r">${qlab(f.pf.period)}<div class="muted sm">filed ${esc(f.pf.filed)}</div></td></tr>`).join("")}</tbody></table></div></section>`;
  $("#app").innerHTML = `
  <div class="toprow"><div><h1>${esc(TITLE[BOOK])}</h1>${healthLine(F)}</div></div>
  <section class="card"><h4>Conviction buys, ${qlab(F.period)}${filed}</h4>
   <div class="metric">A new position of ${pct(buy[0])} of the book or more, or shares bought worth ${pct(buy[1])} of the book or more at the quarter-end price (a weight that rose with the price does not count). Ordered by the share of the book bought. Funds and ETFs left out. "Late" = disclosed in a later amendment, not in the 13F itself.</div>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th>${sortHead("buys", "pts", "Share of Books Bought")}<th>Fund: share of its book bought</th><th>Flags</th><th class="r">Quarter-end price</th><th class="r">Latest</th>${sortHead("buys", "since", "Since quarter end")}</tr></thead>
   <tbody>${buyRows(F.buys || [])}</tbody></table></div></section>
  <section class="card"><h4>Large sales, ${qlab(F.period)}${filed}</h4>
   <div class="metric">A position of ${pct(sell[0])} of the book or more sold out, or shares sold worth ${pct(sell[1])} of the book or more.</div>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th>${sortHead("sells", "pts", "Share of Books Sold")}<th>Fund: share of its book sold</th><th class="r">Quarter-end price</th><th class="r">Latest</th>${sortHead("sells", "since", "Since quarter end")}</tr></thead>
   <tbody>${sellRows(F.sells || [])}</tbody></table></div></section>
  <section class="card"><h4>Top concentrated positions, ${qlab(F.period)}${filed}</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Stock</th><th class="r">Allocation (change this quarter)</th>${sortHead("conc", "pl", "Their est. P&L")}<th>Also owned by</th><th class="r">Quarter-end price</th><th class="r">Latest</th>${sortHead("conc", "since", "Since quarter end")}</tr></thead>
   <tbody id="conc">${concRows(F.conc || [])}</tbody></table></div></section>
  ${fundsTable}
  ${H.length ? `<section class="card"><h4>Honorary mentions</h4>
   <div class="tablewrap"><table class="crash fund"><thead><tr><th>Fund</th><th class="r">5-Year, Per Year</th><th class="r">Vs ${XN}</th><th class="r">3-Year, Per Year</th><th class="r">Record in Window, Per Year</th><th class="r">Last Quarter</th><th class="r">Est. P&L on Current Holdings</th><th class="r">13F Value</th><th class="r">Holdings</th></tr></thead>
   <tbody>${H.map(f => `<tr class="go" data-cik="${f.cik}"><td><b>${esc(f.name)}</b>${f.manager ? `<div class="muted sm">${esc(f.manager)}</div>` : ""}</td>
     <td class="r">${p1(f.a5,1)}</td><td class="r">${f.a5 == null ? "–" : pts(f.a5 - X.a5)}</td><td class="r">${p1(f.a3,1)}</td>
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
  const pf = f.pf, X = FUNDS.bench[FUNDS.bench_name], XN = FUNDS.bench_name, ranked = FUNDS.ranked !== false;
  let n = 25;
  const draw = () => {
    $("#hold").innerHTML = pf.rows.slice(0, n).map(x => `<tr><td><b>${esc(x.t || "–")}</b><div class="muted sm">${esc(x.n)}</div></td>
      <td class="r"><span class="num">${(x.w*100).toFixed(2)}%</span><div class="wbar"><i style="width:${Math.min(100, x.w / pf.rows[0].w * 100)}%"></i></div></td>
      <td>${actCell(x)}${x.late ? ` <span class="dn sm" title="Disclosed late, in an amendment filed ${esc(x.late)}">late</span>` : ""}</td><td class="r">${shs(x.sh)}</td><td class="r">${big(x.v)}</td>
      <td class="r" title="Shares added each quarter priced at that quarter's average close; sales leave the average unchanged. Held since ${esc(qlab(x.first))}${x.early ? " (already held at the fund's first 13F: cost from then)" : ""}${x.chk ? ". The 13F's price for this position differs from the market price: reporting error in the filing" : ""}">${x.cost ? "$" + x.cost.toFixed(2) : "–"}${x.early ? "*" : ""} <span class="num ${sgn(x.pl)}">${p1(x.pl, 1)}</span>${x.chk ? ` <span class="dn" title="13F price differs from the market price">!</span>` : ""}</td>
      <td class="r">${x.px ? "$" + x.px.toFixed(2) : "–"}</td><td class="r ${sgn(x.since)}">${p1(x.since, 1)}</td></tr>`).join("");
    $("#hm").innerHTML = pf.rows.length > n ? `<button id="hb">Show all ${pf.rows.length}</button>` : "";
    if (pf.rows.length > n) $("#hb").onclick = () => { n = pf.rows.length; draw(); };
  };
  const tiles = !ranked ? "" : f.a5 != null ? `<div class="hl"><b>${p1(f.c5)}</b><span>5-year return (${p1(f.a5,1)}/yr)</span></div><div><b>${p1(f.a5 - X.a5,1).replace("%","")}</b><span>points a year ahead of ${XN}</span></div>
   <div><b>${f.beat} of 5</b><span>years ahead of ${XN}</span></div>${f.luck != null ? `<div title="How often a fund with no skill and this fund's swings around ${XN} (tracking error ${pct(f.te)} a year) passes the same filter"><b>${pct(f.luck)}</b><span>luck odds</span></div>` : ""}${f.after && f.after.af != null && f.after.bf != null ? `<div title="Same top 20 bought at the first close after each 13F was filed: ${p1(f.after.af,1)} a year, ${XN} ${p1(f.after.bf,1)} over the same dates. Daily prices cover ${pct(f.after.cov)} of the top-20 value in the weakest quarter."><b>${p1(f.after.af - f.after.bf,1).replace("%","")}</b><span>points a year ahead of ${XN} if bought after each filing</span></div>` : ""}<div><b>${p1(f.a3,1)}</b><span>3-year return per year</span></div>${f.cov_min != null ? `<div title="Share of the top-20 value with a price in the weakest of the 20 quarters (${qlab(f.cov_minq)})"><b>${pct(f.cov_min)}</b><span>of the top 20 priced in the weakest quarter</span></div>` : ""}`
   : f.cs != null ? `<div class="hl"><b>${p1(f.cs)}</b><span>since ${esc(qlab(f.since))} (${p1(f.as,1)}/yr)</span></div><div><b>${p1(f.a3,1)}</b><span>3-year return per year</span></div>` : "";
  $("#app").innerHTML = `
  <div class="toprow"><div><div class="sm"><a href="#/${BOOK}">← ${esc(TITLE[BOOK])}</a></div><h1>${esc(f.name)}</h1>
   <div class="muted">${f.manager ? esc(f.manager) + " · " : ""}${f.type === "honorary" ? "Honorary mention · " : ""}${qlab(pf.period)} 13F filed ${esc(pf.filed)} · ${big(pf.value)} in ${pf.n} US positions</div></div></div>
  ${tiles ? `<div class="tiles">${tiles}</div>` : ""}
  <section class="card"><h4>Holdings, ${qlab(pf.period)}</h4><div class="metric">By share of the portfolio. Activity vs ${qlab(pf.prev)}. P&L = latest close vs estimated average cost (each quarter's purchases at that quarter's average price). * = already held at the fund's first 13F (${qlab(pf.first13f)}): cost from then. ! = the filing's price differs from the market. "Late" = disclosed in a later amendment.</div>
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
