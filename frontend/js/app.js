import { api, session } from "./api.js";

// ---------------------------------------------------------------- tiny DOM helpers (no innerHTML with data)
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}
const view = () => document.getElementById("view");
const pct = (x, d = 1) => (x == null || isNaN(x) ? "–" : `${(Number(x) * 100).toFixed(d)}%`);
const num = (x, d = 0) => Number(x).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });
const money = x => `$${num(x, 0)}`;
const COLORS = { actual: "#1f2937", sales: "#9ca3af", baseline: "#d97706", model: "#2563eb", good: "#059669", bad: "#dc2626" };
const charts = [];

function clearCharts() { while (charts.length) charts.pop().destroy(); }
function chart(canvas, config) {
  if (!window.Chart) { canvas.replaceWith(h("p", { class: "muted" }, "Charts need an internet connection (Chart.js CDN).")); return; }
  const c = new window.Chart(canvas, config); charts.push(c); return c;
}
function card(title, ...body) { return h("section", { class: "card" }, h("h2", {}, title), ...body); }
function loading() { return h("p", { class: "muted" }, "Loading…"); }

// An error message a person can act on: what happened, a reference to quote, and a way to retry.
function errorBox(err, retry) {
  const ref = err && err.requestId ? h("span", { class: "ref" }, `Reference: ${err.requestId}`) : null;
  const detailList = err && err.details && err.details.length
    ? h("ul", {}, err.details.slice(0, 5).map(d => h("li", {}, `${d.field}: ${d.problem}`))) : null;
  return h("div", { class: "alert", role: "alert" },
    h("strong", {}, titleFor(err)), " ", (err && err.message) || String(err), detailList,
    h("div", { class: "alert-actions" }, ref, retry ? h("button", { onclick: retry }, "Try again") : null));
}
function titleFor(err) {
  const s = err && err.status;
  if (s === 0 || s === 502 || s === 503 || s === 504 || s === 408) return "Connection problem.";
  if (s === 401) return "Sign-in failed.";
  if (s === 423) return "Account locked.";
  if (s === 403) return "Not allowed.";
  if (s === 404) return "Not found.";
  if (s === 409) return "Conflict.";
  if (s === 422) return "Check your input.";
  return "Something went wrong.";
}

// Toasts for errors that happen outside a page render (button clicks, unexpected script errors).
function toast(message, kind = "error") {
  let box = document.getElementById("toasts");
  if (!box) { box = h("div", { id: "toasts", "aria-live": "assertive" }); document.body.append(box); }
  const t = h("div", { class: `toast ${kind}` }, message, h("button", { class: "link", "aria-label": "Dismiss", onclick: () => t.remove() }, "×"));
  box.append(t);
  setTimeout(() => t.remove(), kind === "error" ? 9000 : 4000);
}
window.addEventListener("unhandledrejection", e => {
  const err = e.reason || {};
  toast(err.requestId ? `${err.message} (Reference: ${err.requestId})` : (err.message || "Unexpected error."));
});
window.addEventListener("error", e => {
  if (e.message && !String(e.filename || "").includes("cdn.jsdelivr")) toast("Unexpected error in the page. Reload and try again.");
});
window.addEventListener("offline", () => toast("You are offline. Changes will not be saved until you reconnect."));
window.addEventListener("online", () => toast("Back online.", "ok"));

async function render(build) {
  clearCharts();
  const root = view();
  root.replaceChildren(loading());
  try { root.replaceChildren(...[await build()].flat()); }
  catch (err) {
    console.error(err);
    root.replaceChildren(errorBox(err, () => render(build)));
  }
}

// ---------------------------------------------------------------- views
function loginView() {
  document.getElementById("topbar").hidden = true;
  const msg = h("div", { class: "alert", hidden: true, id: "login-msg" });
  const email = h("input", { type: "email", required: true, autocomplete: "username", id: "email" });
  const password = h("input", { type: "password", required: true, autocomplete: "current-password", id: "password" });
  const submit = h("button", { type: "submit", class: "primary" }, "Sign in");
  const form = h("form", {
    class: "login card", onsubmit: async e => {
      e.preventDefault(); msg.hidden = true;
      submit.disabled = true; submit.textContent = "Signing in…";
      try {
        const r = await api("/api/auth/login", { method: "POST", body: { email: email.value.trim(), password: password.value } });
        session.save(r.access_token, r.user);
        location.hash = "#/overview";
      } catch (err) {
        (document.getElementById("login-msg") || msg).replaceWith(Object.assign(errorBox(err), { id: "login-msg" }));
      } finally { submit.disabled = false; submit.textContent = "Sign in"; }
    }
  },
    h("div", { class: "brand big" }, h("span", { class: "logo" }, "C"), " Copperleaf Demand Planner"),
    h("p", { class: "muted" }, "Sign in to see forecasts, accuracy and the ingredient order plan."),
    msg,
    h("label", { for: "email" }, "Email"), email,
    h("label", { for: "password" }, "Password"), password,
    submit);
  view().replaceChildren(form);
}

async function overviewView() {
  const [sc, weekly, fwd, stock] = await Promise.all([
    api("/api/scorecard"), api("/api/sales/weekly"), api("/api/forecast"), api("/api/stockouts/by-weekday")]);
  const overall = sc.metrics.find(m => m.scope === "overall" && m.grain === "weekly_item");
  const sim = Object.fromEntries(sc.simulation.map(s => [s.policy, s]));
  const cur = sim.current_rule, plan = sim.forecast_based;
  const kpi = (label, now, before, lowerIsBetter = true, note = "") => {
    const better = lowerIsBetter ? Number(now) < Number(before) : Number(now) > Number(before);
    return h("div", { class: "kpi" }, h("div", { class: "kpi-label" }, label),
      h("div", { class: "kpi-value" }, pct(now)),
      h("div", { class: `kpi-delta ${better ? "good" : "bad"}` }, `vs ${pct(before)} ${note}`));
  };
  const reduction = 1 - overall.wape_model / overall.wape_baseline;
  const kpis = h("div", { class: "kpis" },
    kpi("Weekly forecast error (WAPE)", overall.wape_model, overall.wape_baseline, true, "current method"),
    kpi("Lost sales (share of demand)", plan.lost_units_pct, cur.lost_units_pct, true, "current rule"),
    kpi("Item-days with a stockout", plan.stockout_rate, cur.stockout_rate, true, "current rule"),
    kpi("Waste (share of purchases)", plan.waste_pct_cost, cur.waste_pct_cost, true, "current rule"));

  // weekly history (last 26 weeks) + forward forecast by week
  // full weeks only (a partial week at either end would look like a collapse in demand)
  const lastWeek = weekly[weekly.length - 1];
  const hist = weekly.filter(r => r !== lastWeek || Number(r.days_in_data) >= 6).slice(-26);
  const fwdWeeks = {}, fwdDays = {};
  for (const r of fwd) {
    const [y, m, dd] = r.date.split("-").map(Number);
    const d = new Date(Date.UTC(y, m - 1, dd)); const day = (d.getUTCDay() + 6) % 7; d.setUTCDate(d.getUTCDate() - day);
    const k = d.toISOString().slice(0, 10);
    fwdWeeks[k] = (fwdWeeks[k] || 0) + Number(r.forecast); fwdDays[k] = (fwdDays[k] || new Set()).add(r.date);
  }
  for (const k of Object.keys(fwdWeeks)) if (fwdDays[k].size < 6) delete fwdWeeks[k];
  const labels = [...hist.map(r => r.week_start), ...Object.keys(fwdWeeks).filter(k => !hist.some(r => r.week_start === k))];
  const c1 = h("canvas", { height: 110 });
  const c2 = h("canvas", { height: 160 });
  const order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const stockSorted = order.map(d => stock.find(s => s.day_of_week === d) || { stockout_pct: 0 });
  queueMicrotask(() => {
    chart(c1, { type: "line", data: { labels, datasets: [
      { label: "Units sold (all stores)", data: labels.map(l => { const r = hist.find(x => x.week_start === l); return r ? Number(r.units_sold) : null; }), borderColor: COLORS.actual, tension: .2, pointRadius: 0 },
      { label: "Forecast", data: labels.map(l => fwdWeeks[l] ?? null), borderColor: COLORS.model, borderDash: [6, 4], tension: .2, pointRadius: 3 }] },
      options: { plugins: { legend: { position: "bottom" } }, scales: { y: { beginAtZero: false } } } });
    chart(c2, { type: "bar", data: { labels: order.map(d => d.slice(0, 3)), datasets: [
      { label: "Stockout item-days (%)", data: stockSorted.map(s => Number(s.stockout_pct)), backgroundColor: order.map(d => d === "Sunday" ? COLORS.bad : "#cbd5e1") }] },
      options: { plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, title: { display: true, text: "%" } } } } });
  });
  return [
    h("div", { class: "page-head" }, h("h1", {}, "Overview"),
      h("p", { class: "muted" }, `Backtest ${sc.run.holdout_start} to ${sc.run.holdout_end} · forecast ${sc.run.horizon_start} to ${sc.run.horizon_end} · run #${sc.run.run_id}`)),
    h("p", { class: "lead" }, `The forecast is ${pct(reduction, 0)} more accurate than the current method. Replayed on the backtest, the forecast-based order plan cut lost sales from ${pct(cur.lost_units_pct)} to ${pct(plan.lost_units_pct)} with waste at ${pct(plan.waste_pct_cost)} of purchases (was ${pct(cur.waste_pct_cost)}).`),
    kpis,
    h("div", { class: "grid2" },
      card("Weekly demand: history and forecast (full weeks)", c1),
      card("Stockouts pile up on Sundays (history)", c2,
        h("p", { class: "muted small" }, "Deliveries arrive Monday and Thursday, so Sunday is the last day on Thursday's stock after the weekend rush."))),
  ];
}

async function forecastView() {
  const [items, locs] = await Promise.all([api("/api/items"), api("/api/locations")]);
  const itemSel = h("select", {}, items.map(i => h("option", { value: i.item_id }, `${i.item_id} · ${i.item_name}`)));
  const locSel = h("select", {}, h("option", { value: "" }, "All locations"), locs.map(l => h("option", { value: l.location_id }, l.location_name)));
  const c1 = h("canvas", { height: 110 }), c2 = h("canvas", { height: 90 });
  const stats = h("p", { class: "muted" });
  const draw = async () => {
    clearCharts();
    const q = `item_id=${encodeURIComponent(itemSel.value)}${locSel.value ? `&location_id=${encodeURIComponent(locSel.value)}` : ""}`;
    const [bt, fw] = await Promise.all([api(`/api/backtest?${q}`), api(`/api/forecast?${q}`)]);
    const sum = k => bt.reduce((a, r) => a + Number(r[k] || 0), 0);
    const err = k => bt.reduce((a, r) => a + Math.abs(Number(r[k]) - Number(r.actual)), 0) / Math.max(sum("actual"), 1e-9);
    stats.textContent = `Backtest daily error for this selection (WAPE): model ${pct(err("forecast"))}, current method ${pct(err("baseline"))}.`;
    chart(c1, { type: "line", data: { labels: bt.map(r => r.date), datasets: [
      { label: "True demand", data: bt.map(r => Number(r.actual)), borderColor: COLORS.actual, pointRadius: 0, borderWidth: 1.5 },
      { label: "Observed sales", data: bt.map(r => Number(r.units_sold)), borderColor: COLORS.sales, pointRadius: 0, borderWidth: 1 },
      { label: "Current method (4-week same-day average)", data: bt.map(r => Number(r.baseline)), borderColor: COLORS.baseline, pointRadius: 0, borderWidth: 1.5 },
      { label: "Model forecast", data: bt.map(r => Number(r.forecast)), borderColor: COLORS.model, pointRadius: 0, borderWidth: 2 }] },
      options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" } } } });
    chart(c2, { type: "bar", data: { labels: fw.map(r => r.date), datasets: [
      { label: "Forecast units", data: fw.map(r => Number(r.forecast)), backgroundColor: COLORS.model }] },
      options: { plugins: { legend: { display: false } } } });
  };
  const errSlot = h("div");
  const safeDraw = () => { errSlot.replaceChildren(); draw().catch(e => errSlot.replaceChildren(errorBox(e, safeDraw))); };
  itemSel.addEventListener("change", safeDraw);
  locSel.addEventListener("change", safeDraw);
  queueMicrotask(safeDraw);
  return [h("div", { class: "page-head" }, h("h1", {}, "Forecast"),
      h("div", { class: "filters" }, h("label", {}, "Item ", itemSel), h("label", {}, "Location ", locSel))),
    errSlot,
    card("Backtest: Sep 1 to Nov 30, 2026", stats, c1),
    card("Next 21 days", c2)];
}

async function scorecardView() {
  const sc = await api("/api/scorecard");
  const rows = sc.metrics.filter(m => m.grain === "weekly_item");
  rows.sort((a, b) => (a.scope === "overall" ? -1 : b.scope === "overall" ? 1 : a.scope.localeCompare(b.scope)));
  const better = (m, b) => (Number(m) <= Number(b) ? "good" : "bad");
  const table = h("table", {},
    h("thead", {}, h("tr", {}, ["Item", "WAPE model", "WAPE current", "Value added", "MAPE model", "MAPE current", "Bias model", "Bias current"].map(t => h("th", {}, t)))),
    h("tbody", {}, rows.map(r => h("tr", { class: r.scope === "overall" ? "total" : "" },
      h("td", {}, r.scope === "overall" ? "All items" : `${r.scope} · ${r.item_name}`),
      h("td", { class: better(r.wape_model, r.wape_baseline) }, pct(r.wape_model)), h("td", {}, pct(r.wape_baseline)),
      h("td", { class: Number(r.fva) >= 0 ? "good" : "bad" }, `${(Number(r.fva) * 100).toFixed(1)} pts`),
      h("td", {}, pct(r.mape_model)), h("td", {}, pct(r.mape_baseline)),
      h("td", {}, pct(r.bias_model)), h("td", {}, pct(r.bias_baseline))))));
  const daily = sc.metrics.find(m => m.scope === "overall" && m.grain === "daily_item_location");
  return [h("div", { class: "page-head" }, h("h1", {}, "Forecast accuracy")),
    card("Weekly, by item (summed over locations), scored on true demand",
      h("p", { class: "muted small" }, "WAPE = total absolute error ÷ total demand. Value added = current WAPE − model WAPE. Bias above 0 means over-forecasting."),
      h("div", { class: "table-wrap" }, table),
      h("p", { class: "muted small" }, `Daily store-item level: model WAPE ${pct(daily.wape_model)} vs current ${pct(daily.wape_baseline)}. Daily store-item demand is small and noisy, so errors are larger at that level.`))];
}

async function ordersView() {
  const [plan, locs] = await Promise.all([api("/api/order-plan"), api("/api/locations")]);
  if (!plan.length) return card("Order plan", h("p", {}, "No orders planned."));
  const dates = [...new Set(plan.map(r => r.delivery_date))];
  const dateSel = h("select", {}, dates.map(d => h("option", { value: d }, `Delivery ${d}`)));
  const locSel = h("select", {}, h("option", { value: "" }, "All locations (totals)"), locs.map(l => h("option", { value: l.location_id }, l.location_name)));
  const holder = h("div", { class: "table-wrap" });
  const total = h("p", { class: "lead" });
  let current = [];
  const draw = () => {
    const rows = plan.filter(r => r.delivery_date === dateSel.value && (!locSel.value || r.location_id === locSel.value));
    const agg = {};
    for (const r of rows) {
      const k = r.ingredient_id;
      agg[k] ||= { ingredient: r.ingredient_name, unit: r.unit, case_size: Number(r.case_size), usage: 0, safety: 0, onhand: 0, qty: 0, cases: 0, cost: 0 };
      const a = agg[k]; a.usage += +r.forecast_usage; a.safety += +r.safety_stock; a.onhand += +r.on_hand_est; a.qty += +r.order_qty; a.cases += +r.order_cases; a.cost += +r.order_cost;
    }
    current = Object.values(agg).sort((a, b) => b.cost - a.cost);
    const sumCost = current.reduce((s, a) => s + a.cost, 0);
    total.textContent = `Order placed ${rows[0]?.order_date ?? "–"} for delivery ${dateSel.value}: ${money(sumCost)} ${locSel.value ? "for this location" : "across all locations"}.`;
    holder.replaceChildren(h("table", {},
      h("thead", {}, h("tr", {}, ["Ingredient", "Forecast use", "Safety stock", "Stock still good", "Order", "Cases", "Cost"].map(t => h("th", {}, t)))),
      h("tbody", {}, current.map(a => h("tr", {}, h("td", {}, a.ingredient),
        h("td", {}, `${num(a.usage, 1)} ${a.unit}`), h("td", {}, num(a.safety, 1)), h("td", {}, num(a.onhand, 1)),
        h("td", {}, `${num(a.qty, 0)} ${a.unit}`), h("td", {}, num(a.cases)), h("td", {}, money(a.cost)))))));
  };
  const exportCsv = () => {
    const head = "ingredient,unit,forecast_use,safety_stock,stock_good,order_qty,cases,cost\n";
    const body = current.map(a => [a.ingredient, a.unit, a.usage.toFixed(2), a.safety.toFixed(2), a.onhand.toFixed(2), a.qty.toFixed(2), a.cases, a.cost.toFixed(2)]
      .map(v => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\n");
    const url = URL.createObjectURL(new Blob([head + body], { type: "text/csv" }));
    h("a", { href: url, download: `order-plan-${dateSel.value}-${locSel.value || "all"}.csv` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  dateSel.addEventListener("change", draw); locSel.addEventListener("change", draw);
  draw();
  return [h("div", { class: "page-head" }, h("h1", {}, "Ingredient order plan"),
      h("div", { class: "filters" }, dateSel, locSel, h("button", { onclick: exportCsv }, "Export CSV"))),
    total,
    card("Orders by ingredient", h("p", { class: "muted small" }, "Order = forecast use during the delivery's cover days + safety stock − stock still within shelf life, rounded up to full cases. Deliveries: Monday (covers Mon–Wed) and Thursday (covers Thu–Sun)."), holder)];
}

async function summaryView() {
  const out = [h("div", { class: "page-head" }, h("h1", {}, "AI planner summary"))];
  const body = h("div");
  const show = s => {
    const c = s.check_details || s.check;
    body.replaceChildren(card(`Weekly note · ${s.model_name}`,
      h("span", { class: `badge ${c.passed ? "good" : "bad"}` }, c.passed ? "Fact check passed" : "Fact check FAILED – do not send"),
      h("div", { class: "summary-text" }, s.summary_text),
      h("p", { class: "muted small" }, `${c.numbers_checked} numbers checked against the facts. Unmatched numbers: ${c.unmatched_numbers.length ? c.unmatched_numbers.join(", ") : "none"}. Unknown items: ${c.unknown_names.length ? c.unknown_names.join(", ") : "none"}.`),
      s.facts ? h("details", {}, h("summary", {}, "Facts given to the AI"), h("pre", {}, JSON.stringify(s.facts, null, 2))) : null));
  };
  if (session.isAdmin) {
    const btn = h("button", { class: "primary", onclick: async () => {
      btn.disabled = true; btn.textContent = "Generating…";
      try { show(await api("/api/summaries", { method: "POST", timeoutMs: 120000 })); toast("Summary created.", "ok"); }
      catch (e) { body.prepend(errorBox(e)); }
      finally { btn.disabled = false; btn.textContent = "Generate new summary"; }
    } }, "Generate new summary");
    out[0].append(btn);
  }
  try { show(await api("/api/summaries/latest")); }
  catch (e) {
    if (e.status === 404) body.replaceChildren(h("p", { class: "muted" }, session.isAdmin ? "No summary yet. Generate one." : "No summary yet. Ask an admin to generate one."));
    else body.replaceChildren(errorBox(e, () => render(summaryView)));
  }
  out.push(body);
  return out;
}

async function adminView() {
  if (!session.isAdmin) return errorBox(new Error("Admin role required."));
  const [users, runs, log] = await Promise.all([api("/api/users"), api("/api/runs"), api("/api/users/audit-log?limit=50")]);
  const msg = h("div", { class: "alert", hidden: true });
  const flash = (text, ok = false) => {
    const current = document.getElementById("admin-msg") || msg;
    if (typeof text === "object") { current.replaceWith(Object.assign(errorBox(text), { id: "admin-msg" })); return; }
    const fresh = Object.assign(h("div", { class: ok ? "alert ok" : "alert" }, text), { id: "admin-msg" });
    current.replaceWith(fresh);
  };
  msg.id = "admin-msg";
  const reload = () => render(adminView);

  const runBtn = h("button", { class: "primary", onclick: async () => {
    try { const r = await api("/api/runs", { method: "POST" }); flash(`Forecast run #${r.run_id} started. It takes about a minute.`, true); setTimeout(reload, 1500); }
    catch (e) { flash(e); }
  } }, "Run forecast now");
  const runsTable = h("table", {}, h("thead", {}, h("tr", {}, ["Run", "Started", "By", "Status", "Horizon"].map(t => h("th", {}, t)))),
    h("tbody", {}, runs.map(r => h("tr", {}, h("td", {}, `#${r.run_id}`), h("td", {}, new Date(r.created_at).toLocaleString()),
      h("td", {}, r.created_by_email || "scheduler"), h("td", {}, h("span", { class: `badge ${r.status === "succeeded" ? "good" : r.status === "failed" ? "bad" : ""}` }, r.status)),
      h("td", { class: r.status === "failed" ? "bad" : "" }, r.horizon_start ? `${r.horizon_start} → ${r.horizon_end}` : (r.error_message || (r.status === "running" ? "Running…" : "–")))))));
  if (runs.some(r => r.status === "running")) setTimeout(() => { if (location.hash === "#/admin") reload(); }, 5000);

  const f = { email: h("input", { type: "email", required: true }), name: h("input", { required: true }),
    pass: h("input", { type: "password", required: true, minlength: 10, autocomplete: "new-password" }),
    role: h("select", {}, h("option", { value: "user" }, "User (view only)"), h("option", { value: "admin" }, "Admin")) };
  const createForm = h("form", { class: "inline-form", onsubmit: async e => {
    e.preventDefault();
    try { await api("/api/users", { method: "POST", body: { email: f.email.value, full_name: f.name.value, password: f.pass.value, role: f.role.value } }); flash("User created.", true); reload(); }
    catch (err) { flash(err); }
  } }, h("label", {}, "Email ", f.email), h("label", {}, "Name ", f.name), h("label", {}, "Temporary password ", f.pass), h("label", {}, "Role ", f.role), h("button", { type: "submit" }, "Add user"));

  const me = session.user.user_id;
  const usersTable = h("table", {}, h("thead", {}, h("tr", {}, ["Email", "Name", "Role", "Status", "Last sign-in", ""].map(t => h("th", {}, t)))),
    h("tbody", {}, users.map(u => {
      const roleSel = h("select", { disabled: u.user_id === me, onchange: async e => {
        try { await api(`/api/users/${u.user_id}`, { method: "PATCH", body: { role: e.target.value } }); flash("Role updated.", true); }
        catch (err) { toast(err.message); reload(); } } },
        h("option", { value: "user", selected: u.role === "user" }, "user"), h("option", { value: "admin", selected: u.role === "admin" }, "admin"));
      const toggle = h("button", { class: "link", disabled: u.user_id === me, onclick: async () => {
        try { await api(`/api/users/${u.user_id}`, { method: "PATCH", body: { is_active: !u.is_active } }); reload(); }
        catch (err) { toast(err.message); } } }, u.is_active ? "Deactivate" : "Activate");
      return h("tr", {}, h("td", {}, u.email), h("td", {}, u.full_name), h("td", {}, roleSel),
        h("td", {}, u.is_active ? "Active" : "Inactive"), h("td", {}, u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "never"), h("td", {}, toggle));
    })));

  const logTable = h("table", {}, h("thead", {}, h("tr", {}, ["When", "User", "Action", "Detail"].map(t => h("th", {}, t)))),
    h("tbody", {}, log.map(a => h("tr", {}, h("td", {}, new Date(a.at).toLocaleString()), h("td", {}, a.email || "–"), h("td", {}, a.action), h("td", { class: "mono" }, JSON.stringify(a.detail))))));

  return [h("div", { class: "page-head" }, h("h1", {}, "Admin")), msg,
    card("Forecast runs", h("p", { class: "muted small" }, "Retrains the model weekly over the backtest, scores it, replays both ordering policies and builds the next 21-day order plan."), runBtn, h("div", { class: "table-wrap" }, runsTable)),
    card("Users", createForm, h("div", { class: "table-wrap" }, usersTable)),
    card("Audit log (latest 50)", h("div", { class: "table-wrap" }, logTable))];
}

// ---------------------------------------------------------------- router
const routes = { "#/overview": overviewView, "#/forecast": forecastView, "#/scorecard": scorecardView,
  "#/orders": ordersView, "#/summary": summaryView, "#/admin": adminView };

function route() {
  if (!session.token) { if (location.hash !== "#/login") location.hash = "#/login"; return loginView(); }
  const hash = routes[location.hash] ? location.hash : "#/overview";
  if (hash !== location.hash) { location.hash = hash; return; }
  document.getElementById("topbar").hidden = false;
  document.getElementById("who").textContent = `${session.user.full_name} (${session.user.role})`;
  for (const a of document.querySelectorAll("#nav a")) {
    a.classList.toggle("active", a.getAttribute("href") === hash);
    if (a.hasAttribute("data-admin")) a.hidden = !session.isAdmin;
  }
  render(routes[hash]);
}

document.getElementById("logout").addEventListener("click", () => { session.clear(); location.hash = "#/login"; });
window.addEventListener("hashchange", route);
route();
