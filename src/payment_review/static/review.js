"use strict";

const byId = (id) => document.getElementById(id);
const replayMode = document.body.dataset.mode === "replay";
const scenarioButtons = [...document.querySelectorAll("[data-example]")];
const viewButtons = [...document.querySelectorAll("[data-view]")];
const inputs = ["description", "as_of", "channel", "status", "age_hours", "retry_count",
  "repeated_posting", "customer_denies", "rejection_record"];
const reasons = {
  no_applicable_policy: "No applicable policy was found for this payment date.",
  uncertain_queue: "The intake signals are insufficient or point to multiple queues.",
  conflicting_policy: "Applicable policies specify different review actions.",
  retrieval_unavailable: "Policy search is temporarily unavailable.",
  draft_unavailable: "The drafting service is temporarily unavailable.",
  invalid_citation: "The generated draft failed citation validation."
};
const decisionNames = { approve: "Approved", revise: "Revision requested", defer: "Deferred" };
const replayKey = "transfertrace.replay.v1";
let examples;
let snapshots;
let records = {};
let selected = "pending";
let current;
let previewing = false;
let pendingIntake;
let pendingReview;
let busy = false;

async function request(path, method = "GET", data = null) {
  const options = { method };
  if (data !== null) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) {
    if (typeof payload.detail === "string") {
      throw new Error(payload.detail.replaceAll("_", " "));
    }
    throw new Error("Please check the case details and try again.");
  }
  return payload;
}

function readRecords() {
  try {
    const saved = JSON.parse(localStorage.getItem(replayKey) || "{}");
    return saved && typeof saved === "object" && !Array.isArray(saved) ? saved : {};
  } catch {
    return {};
  }
}

function saveRecord(value) {
  records[value.id] = value;
  const retained = Object.entries(records).slice(-40);
  records = Object.fromEntries(retained);
  try {
    localStorage.setItem(replayKey, JSON.stringify(records));
  } catch {
    // The scenario remains usable in this tab when browser storage is unavailable.
  }
  return value;
}

function replayCreate(id) {
  if (records[id]) return records[id];
  const snapshot = structuredClone(snapshots[selected]);
  return saveRecord({
    ...snapshot, id, label: scenarioLabel(), scenario: selected, case: examples[selected],
    phase: "awaiting_review", history: []
  });
}

function replayReview(value, decision) {
  const stored = records[value.id];
  if (!stored) throw new Error("This case is unavailable.");
  const match = stored.history.find((event) => event.operation_id === decision.operation_id);
  if (match) return stored;
  if (stored.phase !== "awaiting_review" || stored.revision !== decision.expected_revision) {
    throw new Error("This revision is no longer active.");
  }
  if (decision.decision === "approve" && stored.brief.status !== "ready_for_review") {
    throw new Error("This brief needs revision or deferral.");
  }
  if (decision.decision === "revise" && stored.revision >= 3) {
    throw new Error("The revision limit has been reached.");
  }
  const revising = decision.decision === "revise";
  return saveRecord({
    ...stored,
    phase: revising ? "awaiting_review" : decision.decision,
    revision: revising ? stored.revision + 1 : stored.revision,
    history: [...stored.history, { ...decision, actor: "Demo reviewer", recorded_at: new Date().toISOString() }]
  });
}

function toast(message, error = false) {
  const node = byId("notification");
  node.textContent = message;
  node.hidden = !message;
  node.classList.toggle("error", error);
}

function child(tag, content, parent) {
  const element = document.createElement(tag);
  element.textContent = content;
  parent.append(element);
  return element;
}

function scenarioLabel() {
  return scenarioButtons.find((button) => button.dataset.example === selected).querySelector("strong").textContent;
}

function updateSignalCount() {
  const count = inputs.filter((id) => byId(id).type === "checkbox" && byId(id).checked).length;
  byId("signal-count").textContent = String(count);
}

function populate(example = examples[selected]) {
  for (const id of inputs) {
    const field = byId(id);
    if (field.type === "checkbox") field.checked = Boolean(example[id]);
    else field.value = example[id];
    if (replayMode) {
      if (field.type === "checkbox" || field.tagName === "SELECT") field.disabled = true;
      else field.readOnly = true;
    }
  }
  updateSignalCount();
  for (const button of scenarioButtons) {
    const active = selected === button.dataset.example;
    button.classList.toggle("selected", active);
    button.setAttribute("aria-pressed", String(active));
  }
}

function switchView(view) {
  for (const button of viewButtons) {
    const selectedView = button.dataset.view === view;
    button.setAttribute("aria-pressed", String(selectedView));
    byId(button.dataset.view).hidden = !selectedView;
  }
}

function details(label, value, node) {
  const item = child("div", "", node);
  child("dt", label, item);
  child("dd", value, item);
}

function syncButtons() {
  const form = byId("review-form");
  form.querySelector('[value="approve"]').disabled = current?.brief.status !== "ready_for_review";
  form.querySelector('[value="revise"]').disabled = !current || current.revision >= 3;
}

function render(value, example = false, view = "evidence") {
  current = value;
  previewing = example;
  byId("result").hidden = false;
  byId("empty").hidden = true;
  const phase = byId("phase");
  phase.hidden = false;
  phase.dataset.state = value.phase === "approve" ? "approve"
    : value.brief.reason || value.phase === "defer" ? "hold" : "ready";
  phase.textContent = example ? "Example brief" : ({
    awaiting_review: "Awaiting review", approve: "Brief approved", defer: "Case deferred"
  })[value.phase] || value.phase;

  const overview = byId("overview");
  overview.replaceChildren();
  details("Case", example ? "Example" : value.id.slice(0, 8), overview);
  details("Revision", String(value.revision), overview);
  details("Queue", value.brief.queue || "Manual triage", overview);
  details("Procedure", value.brief.suggested_action?.replaceAll("_", " ") || "Manual review", overview);

  const sources = byId("sources");
  sources.replaceChildren();
  byId("evidence-count").textContent = String(value.evidence.length);
  if (value.brief.reason) child("p", reasons[value.brief.reason] || value.brief.reason, sources).className = "hold-note";
  for (const source of value.evidence) {
    const disclosure = child("details", "", sources);
    disclosure.className = "policy";
    disclosure.open = true;
    child("summary", source.title, disclosure);
    child("small", `${source.id} · From ${source.from_date} · Fictional procedure`, disclosure);
    child("p", source.text, disclosure);
  }
  const note = byId("model-note");
  note.hidden = !value.brief.review_note;
  note.textContent = value.brief.review_note ? `Draft note · ${value.brief.review_note}` : "";
  byId("review-form").hidden = example || value.phase !== "awaiting_review";
  byId("note").value = "";
  byId("history-count").textContent = String(value.history.length);
  const history = byId("decisions");
  history.replaceChildren();
  if (!value.history.length) child("li", "No decisions recorded.", history);
  for (const event of value.history) {
    const item = child("li", "", history);
    child("strong", `${decisionNames[event.decision]} · Revision ${event.expected_revision}`, item);
    child("p", event.note, item);
  }
  syncButtons();
  switchView(view);
}

function showEmpty() {
  current = null;
  previewing = false;
  byId("result").hidden = true;
  byId("empty").hidden = false;
  byId("phase").hidden = true;
}

async function openCase(id) {
  const entry = replayMode ? records[id] : await request(`/api/cases/${id}`);
  if (!entry) throw new Error("This case is unavailable.");
  const knownScenario = entry.scenario || scenarioButtons.find((button) =>
    button.querySelector("strong").textContent === entry.label)?.dataset.example;
  const intake = entry.case || examples[knownScenario];
  if (intake) {
    selected = knownScenario || Object.keys(examples).find((key) =>
      inputs.every((id) => (examples[key][id] ?? false) === (intake[id] ?? false))) || null;
    populate(intake);
  }
  render(entry);
  await refreshCases();
}

async function refreshCases() {
  const ids = replayMode ? Object.keys(records).reverse() : (await request("/api/cases")).ids;
  const saved = byId("saved");
  const recent = byId("recent");
  recent.replaceChildren();
  saved.replaceChildren(new Option("Select a case", ""));
  if (!ids.length) child("p", "Your cases will appear here.", recent).className = "rail-empty";
  for (const id of ids) {
    const label = records[id]?.label ? `${records[id].label} · ${id.slice(0, 8)}` : id.slice(0, 8);
    saved.add(new Option(label, id));
  }
  for (const id of ids.slice(0, 6)) {
    const button = child("button", "", recent);
    button.className = "recent-button";
    button.type = "button";
    child("span", records[id]?.label || "Case", button);
    child("small", id.slice(0, 8), button);
    if (current?.id === id && !previewing) button.setAttribute("aria-current", "true");
    button.addEventListener("click", () => run(button, () => openCase(id)));
  }
  if (current && !previewing && ids.includes(current.id)) saved.value = current.id;
}

async function run(button, task) {
  if (busy) return;
  busy = true;
  if (button) button.disabled = true;
  toast("Working…");
  try {
    await task();
    toast("");
  } catch (error) {
    toast(error.message, true);
  } finally {
    busy = false;
    if (button) button.disabled = false;
    syncButtons();
  }
}

byId("case-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(event.submitter, async () => {
    const data = Object.fromEntries(inputs.map((id) => {
      const field = byId(id);
      const value = field.type === "checkbox" ? field.checked
        : field.type === "number" ? field.valueAsNumber : field.value;
      return [id, value];
    }));
    const encoded = JSON.stringify([selected, data]);
    if (pendingIntake?.encoded !== encoded) pendingIntake = { id: crypto.randomUUID(), encoded };
    render(replayMode ? replayCreate(pendingIntake.id)
      : await request(`/api/cases/${pendingIntake.id}`, "PUT", data));
    pendingIntake = null;
    await refreshCases();
    if (window.matchMedia("(max-width: 680px)").matches) byId("review-title").focus();
  });
});

byId("review-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!current || previewing) return;
  run(event.submitter, async () => {
    const data = {
      expected_revision: current.revision,
      decision: event.submitter.value,
      note: byId("note").value.trim()
    };
    if (!data.note) throw new Error("Enter a reviewer note.");
    const fingerprint = current.id + JSON.stringify(data);
    if (pendingReview?.fingerprint !== fingerprint) {
      pendingReview = { fingerprint, operation_id: crypto.randomUUID() };
    }
    const payload = { ...data, operation_id: pendingReview.operation_id };
    render(replayMode ? replayReview(current, payload)
      : await request(`/api/cases/${current.id}/review`, "POST", payload),
    false, data.decision === "revise" ? "evidence" : "history");
    pendingReview = null;
    await refreshCases();
  });
});

for (const button of scenarioButtons) button.addEventListener("click", () => {
  if (busy || !examples) return;
  selected = button.dataset.example;
  populate();
  if (replayMode) render(snapshots[selected], true);
  else showEmpty();
  byId("saved").value = "";
  toast("");
});
for (const button of viewButtons) button.addEventListener("click", () => switchView(button.dataset.view));
for (const id of inputs) if (byId(id).type === "checkbox") byId(id).addEventListener("change", updateSignalCount);
byId("saved").addEventListener("change", (event) => {
  if (event.target.value) run(null, () => openCase(event.target.value));
});
byId("evidence-link").addEventListener("click", () => switchView("evidence"));

run(null, async () => {
  if (replayMode) {
    ({ examples, snapshots } = await request("./snapshot.json"));
    records = readRecords();
    render(snapshots[selected], true);
  } else {
    examples = await request("/api/examples");
  }
  populate();
  await refreshCases();
});
