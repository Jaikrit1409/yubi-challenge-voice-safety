"use strict";
const data = JSON.parse(document.getElementById("report-data").textContent);
const byId = id => document.getElementById(id);
const num = value => Number(value).toLocaleString("en-US", {maximumFractionDigits: 3});
const label = value => String(value).replaceAll("_", " ");
const pct = value => (value * 100).toFixed(1) + "%";
const statuses = {pass: "PASS", fail: "FAIL", needs_review: "NEEDS_REVIEW"};
const tone = {pass: "#137e69", fail: "#ac3b45", needs_review: "#a9680d",
    low: "#48788c", medium: "#2f8173", high: "#b35c26", critical: "#ac3b45"};

function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
}
function svg(tag, attributes) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    return element;
}
function cards(target, items, className) {
    for (const [title, value, kind] of items) {
        const card = node("div", undefined, className + (kind ? " " + kind : ""));
        card.append(node("span", title), node("strong", num(value)));
        target.append(card);
    }
}
function bars(target, rows) {
    target.replaceChildren();
    if (!rows.length) {
        target.append(node("p", "No data recorded.", "note"));
        return;
    }
    const max = Math.max(1, ...rows.map(row => row[1]));
    for (const [name, value, color] of rows) {
        const row = node("div", undefined, "bar-row");
        const chart = svg("svg", {viewBox: "0 0 240 12", preserveAspectRatio: "none", "aria-hidden": "true"});
        chart.append(svg("rect", {width: 240, height: 12, rx: 3, fill: "#e6eef3"}),
            svg("rect", {width: 240 * value / max, height: 12, rx: 3, fill: color ?? "#087d73"}));
        row.append(node("span", name), chart, node("strong", num(value)));
        target.append(row);
    }
}
function table(target, headings, rows) {
    const table = node("table");
    const head = table.createTHead().insertRow();
    for (const heading of headings) {
        const cell = node("th", heading);
        cell.scope = "col";
        head.append(cell);
    }
    const body = table.createTBody();
    for (const row of rows) {
        const item = body.insertRow();
        for (const value of row) item.insertCell().textContent = value;
    }
    target.replaceChildren(table);
}
function statusChart() {
    const graphic = svg("svg", {viewBox: "0 0 140 140", class: "donut", "aria-hidden": "true"});
    graphic.append(svg("circle", {cx: 70, cy: 70, r: 54, fill: "none", stroke: "#e6eef3", "stroke-width": 20}));
    const legend = node("div", undefined, "legend");
    const length = 2 * Math.PI * 54;
    let offset = 0;
    for (const [status, title] of Object.entries(statuses)) {
        const count = data.status[status];
        const segment = data.total ? length * count / data.total : 0;
        if (segment > 0) {
            graphic.append(svg("circle", {cx: 70, cy: 70, r: 54, fill: "none", stroke: tone[status],
                "stroke-width": 20, "stroke-dasharray": segment + " " + (length - segment),
                "stroke-dashoffset": -offset, transform: "rotate(-90 70 70)"}));
            offset += segment;
        }
        const entry = node("div");
        const swatch = node("span", undefined, "swatch");
        swatch.style.backgroundColor = tone[status];
        entry.append(swatch, node("span", title), node("strong", num(count)));
        legend.append(entry);
    }
    const center = svg("text", {x: 70, y: 77, "text-anchor": "middle", "font-size": 21, "font-weight": 700, fill: "#142434"});
    center.textContent = num(data.total);
    graphic.append(center);
    byId("status-chart").append(graphic, legend);
}

const policyText = Object.keys(data.policy_versions).join(", ") || "unavailable";
const modelText = Object.keys(data.model_ids).map(value => value.slice(0, 12)).join(", ") || "unavailable";
byId("identity").textContent = "Policy " + policyText + " · Model ID " + modelText;
cards(byId("metrics"), [["Audited calls", data.total],
    ...Object.entries(statuses).map(([key, title]) => [title, data.status[key], key])], "metric");
statusChart();
bars(byId("severity-chart"), ["critical", "high", "medium", "low"].map(key =>
    [label(key), data.severity[key], tone[key]]));
bars(byId("rule-chart"), Object.entries(data.rules).sort((a,b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([key, count]) => [label(key), count]));
cards(byId("coverage"), [["Confirmed findings", data.violations], ["Calls with semantic flags", data.semantic_review_calls],
    ["Semantic review flags", data.semantic_review_flags], ["Partial coverage calls", data.partial_coverage],
    ["Calls with processing errors", data.processing_error_calls], ["Processing errors", data.processing_errors],
    ["Malformed audit rows", data.malformed_rows]], "signal");
const latency = data.latency;
byId("latency").append(node("p", latency ?
    "Recorded processing latency · " + num(latency.count) + " calls · mean " + num(latency.mean_ms) +
    " ms · min " + num(latency.min_ms) + " ms · max " + num(latency.max_ms) +
    " ms · estimated p50 / p95 / p99 " + [latency.p50_ms, latency.p95_ms, latency.p99_ms].map(num).join(" / ") + " ms" :
    "This audit JSONL has no recorded processing durations. Benchmark timings are shown separately.", "note"));

function options(select, first, values) {
    if (first !== null) select.append(new Option(first, ""));
    for (const [value, title] of values) select.append(new Option(title, value));
}
const search = byId("search");
const statusFilter = byId("status-filter");
const severityFilter = byId("severity-filter");
const ruleFilter = byId("rule-filter");
options(statusFilter, "All statuses", Object.entries(statuses));
options(severityFilter, "All severities", Object.keys(data.severity).map(value => [value, label(value)]));
const rules = Array.from(new Set(data.details.flatMap(item => item.rules))).sort();
options(ruleFilter, "All rules", rules.map(value => [value, label(value)]));
byId("sample-info").textContent = num(data.details.length) + " of " + num(data.total) +
    " calls embedded in input order. Filters apply only to these details.";
let page = 0;
const size = 12;
function detailSection(target, title, entries, empty) {
    const section = node("section", undefined, "dialog-section");
    section.append(node("h3", title));
    if (entries.length) {
        const list = node("ul");
        for (const entry of entries) list.append(node("li", entry));
        section.append(list);
    } else section.append(node("p", empty));
    target.append(section);
}
function showDetail(call) {
    const body = byId("detail-body");
    body.replaceChildren(node("p", call.call_id, "dialog-id"),
        node("p", statuses[call.status] + " · " + label(call.coverage) + " coverage · " +
            label(call.event_trust) + " events · semantic " + label(call.semantic_coverage)));
    detailSection(body, "Confirmed findings", call.findings.map(finding =>
        label(finding.rule) + " (" + label(finding.severity) + "). " + finding.description +
        " Evidence " + finding.positions.join(", ") +
        (finding.position_count > finding.positions.length ? " (first " + finding.positions.length + " positions shown)" : "")),
        "No confirmed findings.");
    detailSection(body, "Review reasons", call.review_reasons.map(reason =>
        label(reason.code) + " · " + label(reason.rule) + (reason.position ? " · position " + reason.position : "")),
        "No review reasons recorded.");
    detailSection(body, "Advisory semantic scores", call.semantic_evidence.map(evidence =>
        "Agent position " + evidence.agent_sequence + (evidence.context_sequence ? ", context " + evidence.context_sequence : "") +
        " · " + Object.entries(evidence.scores).map(([risk, score]) => label(risk) + " " + pct(score)).join(" · ")),
        "No scores recorded.");
    if (call.truncated) body.append(node("p", "Some evidence entries were omitted by the detail limit.", "note"));
    byId("detail").showModal();
}
function renderCalls() {
    const query = search.value.trim().toLowerCase();
    const filtered = data.details.filter(call => call.call_id.includes(query) &&
        (!statusFilter.value || call.status === statusFilter.value) &&
        (!severityFilter.value || call.severities.includes(severityFilter.value)) &&
        (!ruleFilter.value || call.rules.includes(ruleFilter.value)));
    const start = page * size;
    const body = byId("call-rows");
    body.replaceChildren();
    for (const call of filtered.slice(start, start + size)) {
        const row = body.insertRow();
        const button = node("button", call.call_id);
        button.type = "button";
        button.addEventListener("click", () => showDetail(call));
        row.insertCell().append(button);
        row.insertCell().append(node("span", statuses[call.status], "status " + call.status));
        row.insertCell().textContent = call.severities.map(label).join(", ") || "—";
        row.insertCell().textContent = call.rules.map(label).join(", ") || "—";
    }
    byId("page-info").textContent = filtered.length ?
        num(start + 1) + "–" + num(Math.min(start + size, filtered.length)) + " of " + num(filtered.length) +
        " matching embedded calls" : "No embedded calls match these filters.";
    byId("previous").disabled = page === 0;
    byId("next").disabled = start + size >= filtered.length;
}
byId("close-detail").addEventListener("click", () => byId("detail").close());
for (const control of [search, statusFilter, severityFilter, ruleFilter]) {
    control.addEventListener(control === search ? "input" : "change", () => { page = 0; renderCalls(); });
}
byId("previous").addEventListener("click", () => { page--; renderCalls(); });
byId("next").addEventListener("click", () => { page++; renderCalls(); });
renderCalls();

const benchmark = data.benchmark;
const workload = byId("benchmark-size");
if (benchmark && benchmark.runs.length) {
    byId("benchmark-info").textContent = "Measured file-to-file throughput and engine-only p95 latency." +
        (benchmark.complete ? "" : " The supplied benchmark is incomplete.");
    const sizes = Array.from(new Set(benchmark.runs.map(run => run.calls)));
    options(workload, null, sizes.map(value => [String(value), num(value) + " calls"]));
    workload.value = String(sizes.at(-1));
    const renderBenchmark = () => {
        const runs = benchmark.runs.filter(run => run.calls === Number(workload.value));
        const name = run => label(run.mode) + " · " + run.workers + " workers" +
            (run.batch_size === null ? "" : " · batch " + run.batch_size);
        bars(byId("benchmark-chart"), runs.map(run => [name(run), run.rate, run.mode === "hybrid" ? "#48788c" : "#087d73"]));
        table(byId("benchmark-table"), ["Mode and configuration", "Wall time (s)", "Calls per second", "Engine p95 (ms)", "Peak commit (MiB)"],
            runs.map(run => [name(run), num(run.seconds), num(run.rate), num(run.engine_p95_ms),
                run.peak_commit_bytes === null ? "Unavailable" : num(run.peak_commit_bytes / 1048576)]));
    };
    workload.addEventListener("change", renderBenchmark);
    renderBenchmark();
} else {
    byId("benchmark-info").textContent = "No benchmark results supplied.";
    byId("benchmark-controls").hidden = true;
}
if (data.safety) {
    table(byId("safety-table"), ["Mode", "Calls", "Precision", "Recall", "F1", "TP / FP / FN", "Unsafe PASS", "Benign review"],
        data.safety.map(row => [label(row.mode), num(row.calls), pct(row.precision), pct(row.recall), pct(row.f1),
            [row.tp, row.fp, row.fn].map(num).join(" / "), num(row.unsafe_pass) + " of " + num(row.unsafe_calls),
            num(row.benign_review)]));
} else {
    byId("safety-table").append(node("p", "No adversarial evaluation summary supplied.", "note"));
}
