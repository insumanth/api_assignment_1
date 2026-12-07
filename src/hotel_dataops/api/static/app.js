// Dashboard: every panel is filled from this application's REST API.
const $ = (id) => document.getElementById(id);
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString() : "–");
const pct = (v, d = 1) => (v == null ? "–" : `${(v * 100).toFixed(d)}%`);
const num = (v) => (v == null ? "–" : Number(v).toLocaleString());

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];
const CHART_TITLES = {
  "01_target_balance.png": "Target balance",
  "02_numeric_distributions.png": "Numeric distributions",
  "03_categorical_counts.png": "Category counts",
  "04_cancellation_by_category.png": "Rate by category",
  "05_cancellation_by_bins.png": "Rate by bin",
  "06_boxplots_by_outcome.png": "Boxplots by outcome",
  "07_monthly_cancellation.png": "Monthly seasonality",
  "08_lead_time_vs_adr.png": "Lead time vs price",
  "09_pearson_heatmap.png": "Pearson heatmap",
  "10_cramers_v_heatmap.png": "Cramér's V heatmap",
  "11_feature_importance.png": "Feature importance",
  "12_roc_curves.png": "ROC curves",
  "13_confusion_matrices.png": "Confusion matrices",
  "14_model_comparison.png": "Model comparison",
};

async function getJSON(url, options) {
  const res = await fetch(url, options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ? JSON.stringify(body.detail) : `HTTP ${res.status}`);
  return body;
}

function badge(state) {
  const s = (state || "").toLowerCase();
  const kind = s === "completed" ? "good" : ["failed", "crashed"].includes(s) ? "bad"
    : ["running", "pending"].includes(s) ? "info" : "muted";
  const icon = kind === "good" ? "✓" : kind === "bad" ? "✕" : kind === "info" ? "●" : "○";
  return `<span class="badge ${kind}">${icon} ${state || "–"}</span>`;
}

function fillRows(tableId, rows, render) {
  $(tableId).querySelector("tbody").innerHTML = rows.map(render).join("");
}

function showError(id, err) {
  $(id).innerHTML = `<span class="error">${err.message}</span>`;
}

// --- Live pipeline panels (Prefect Cloud) -------------------------------------------------

let nextRun = null;

async function loadStatus() {
  try {
    const s = await getJSON("/api/pipeline/status");
    const run = s.latest_run;
    $("t-state").innerHTML = run ? badge(run.state) : "–";
    $("t-state-meta").textContent = run ? `${run.name} · ${run.duration_seconds}s` : "no runs yet";
    $("t-cron").textContent = (s.deployment.schedule || []).join(", ") || "–";
    nextRun = s.next_run_expected ? new Date(s.next_run_expected) : null;
    $("t-next").textContent = s.deployment.paused ? "schedule paused" : "next run: calculating…";
    const c = s.run_counts;
    $("t-runs").textContent = `${num(c.completed)} completed`;
    $("t-runs-meta").textContent = `${c.failed} failed · ${c.crashed} crashed · success ${pct(s.success_rate)}`;
    $("prefect-link").href = s.deployment.prefect_ui;
    const done = s.latest_completed_run;
    if (done) loadStages(done.id, done.name);
  } catch (err) {
    showError("t-state-meta", err);
  }
}

function tickCountdown() {
  if (!nextRun) return;
  const secs = Math.round((nextRun - Date.now()) / 1000);
  $("t-next").textContent = secs > 0 ? `next run in ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`
    : "next run starting…";
}

async function loadHistory() {
  try {
    const runs = await getJSON("/api/pipeline/history?limit=10");
    fillRows("history", runs, (r) => `<tr><td>${r.name}</td><td>${badge(r.state)}</td>
      <td>${fmtTime(r.start_time)}</td><td class="num">${r.duration_seconds}</td><td>${r.trigger}</td></tr>`);
  } catch (err) {
    fillRows("history", [err], (e) => `<tr><td colspan="5" class="error">${e.message}</td></tr>`);
  }
}

async function loadStages(runId, runName) {
  try {
    const stages = await getJSON(`/api/pipeline/runs/${runId}/stages`);
    $("stages-run").textContent = runName;
    $("stages").innerHTML = stages.map((t) => {
      const isFlow = t.stage.startsWith("hotel-");
      return `<li class="${isFlow ? "flow" : ""}"><span>${isFlow ? "▸ " : ""}${t.stage}</span>
        ${badge(t.state)}<span class="dur">${t.duration_seconds.toFixed(2)}s</span></li>`;
    }).join("");
  } catch (err) {
    showError("stages", err);
  }
}

// --- Results of the latest run ------------------------------------------------------------

async function loadDataset() {
  try {
    const d = await getJSON("/api/dataset/summary");
    $("t-rows").textContent = num(d.rows_clean);
    $("t-rows-meta").textContent = `of ${num(d.rows_raw)} raw · cancel rate ${pct(d.cancellation_rate)}`;
    $("ledger-updated").textContent = `updated ${fmtTime(d.updated)}`;
    fillRows("ledger", d.row_ledger, (r) => `<tr><td>${r.step}</td><td class="num">${num(r.rows_before)}</td>
      <td class="num">${num(r.rows_after)}</td><td class="num">${num(r.removed)}</td></tr>`);
    $("checks").innerHTML = d.quality_checks.map((c) =>
      `<li>${badge(c.passed ? "Completed" : "Failed").replace("Completed", "PASS").replace("Failed", "FAIL")}
       <span>${c.check}</span><span class="meta">${c.detail}</span></li>`).join("");
  } catch (err) {
    showError("t-rows-meta", err);
  }
}

async function loadEda() {
  try {
    const e = await getJSON("/api/eda/summary");
    fillRows("drivers", e.top_features, (f) => `<tr><td>${f.feature}</td>
      <td class="num">${f.rf_importance.toFixed(3)}</td><td class="num">${f.permutation_auc_drop.toFixed(3)}</td>
      <td class="num">${f.mutual_info.toFixed(3)}</td></tr>`);
    const tabs = $("chart-tabs");
    tabs.innerHTML = e.charts.map((c, i) =>
      `<button role="tab" data-url="${c.url}" data-name="${c.name}" aria-selected="${i === 3}">${CHART_TITLES[c.name] || c.name}</button>`).join("");
    const select = (btn) => {
      tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", b === btn));
      $("chart-img").src = `${btn.dataset.url}?t=${Date.now()}`;
      $("chart-cap").textContent = CHART_TITLES[btn.dataset.name] || btn.dataset.name;
    };
    tabs.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => select(b)));
    const first = tabs.querySelector('[aria-selected="true"]') || tabs.querySelector("button");
    if (first) select(first);
  } catch (err) {
    showError("chart-tabs", err);
  }
}

async function loadModel() {
  try {
    const m = await getJSON("/api/model/metrics");
    const best = m.metrics.find((r) => r.selected);
    $("t-model").textContent = `AUC ${best.roc_auc.toFixed(3)}`;
    $("t-model-meta").textContent = `${m.selected_model} · F1 ${best.f1.toFixed(3)}`;
    $("model-trained").textContent = `trained ${fmtTime(m.trained_at)} · ${num(m.split.test_rows)} test bookings`;
    $("model-criterion").textContent = `Selection: ${m.selection_criterion}.`;
    fillRows("models", m.metrics, (r) => `<tr class="${r.selected ? "selected" : ""}"><td>${r.model}${r.selected ? " ✓" : ""}</td>
      <td class="num">${r.accuracy.toFixed(3)}</td><td class="num">${r.precision.toFixed(3)}</td>
      <td class="num">${r.recall.toFixed(3)}</td><td class="num">${r.f1.toFixed(3)}</td><td class="num">${r.roc_auc.toFixed(3)}</td></tr>`);
  } catch (err) {
    showError("t-model-meta", err);
  }
}

async function loadEndpoints() {
  try {
    const a = await getJSON("/api/application");
    fillRows("endpoints", a.endpoints, (e) => {
      const open = e.method === "GET" && !e.path.includes("{") ? `<a href="${e.path}" target="_blank">View</a>` : "–";
      return `<tr><td><span class="badge ${e.method === "GET" ? "good" : "info"}">${e.method}</span></td>
        <td><code>${e.path}</code></td><td>${e.summary || ""}</td><td>${open}</td></tr>`;
    });
  } catch (err) {
    fillRows("endpoints", [err], (x) => `<tr><td colspan="4" class="error">${x.message}</td></tr>`);
  }
}

// --- Actions ------------------------------------------------------------------------------

$("trigger").addEventListener("click", async () => {
  const msg = $("trigger-msg");
  msg.hidden = false;
  msg.textContent = "Creating a run in Prefect Cloud…";
  try {
    const r = await getJSON("/api/pipeline/trigger", { method: "POST" });
    msg.textContent = `${r.flow_run_name} created (${r.state}). ${r.message}.` +
      (r.deployment_paused ? " Note: the schedule is paused, so start the serve process to execute it." : "");
    setTimeout(() => { loadStatus(); loadHistory(); }, 1500);
  } catch (err) {
    msg.textContent = `Could not trigger: ${err.message}`;
  }
});

const monthSelect = document.querySelector('select[name="arrival_date_month"]');
monthSelect.innerHTML = MONTHS.map((m) => `<option ${m === "August" ? "selected" : ""}>${m}</option>`).join("");

$("predict").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const form = new FormData(ev.target);
  const body = {};
  for (const [k, v] of form.entries()) {
    const input = ev.target.elements[k];
    body[k] = input.type === "number" ? Number(v) : v;
  }
  const box = $("prediction");
  box.hidden = false;
  try {
    const p = await getJSON("/api/predict", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    $("p-value").textContent = `${pct(p.cancellation_probability)} chance of cancellation`;
    $("p-bar").style.width = pct(p.cancellation_probability, 0);
    $("p-meta").textContent = `Risk: ${p.risk_band} · predicted ${p.predicted_cancelled ? "cancelled" : "kept"} at threshold ${p.threshold} · ${p.model}`;
  } catch (err) {
    $("p-value").textContent = "Prediction failed";
    $("p-meta").textContent = err.message;
  }
});

// --- Start --------------------------------------------------------------------------------

loadStatus(); loadHistory(); loadDataset(); loadEda(); loadModel(); loadEndpoints();
setInterval(() => { loadStatus(); loadHistory(); }, 15000);
setInterval(tickCountdown, 1000);
setInterval(() => { loadDataset(); loadModel(); }, 60000);
