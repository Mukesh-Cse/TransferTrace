"use strict";

const byId = (id) => document.getElementById(id);
const inputIds = ["description", "as_of", "channel", "status", "age_hours", "retry_count",
  "repeated_posting", "customer_denies", "rejection_record"];
const reasons = {
  no_applicable_policy: "No applicable policy was found for this payment date.",
  uncertain_queue: "The intake signals are insufficient or point to multiple queues.",
  conflicting_policy: "Applicable policies specify different review actions.",
  retrieval_unavailable: "Policy search is temporarily unavailable.",
  draft_unavailable: "The drafting service is temporarily unavailable.",
  invalid_citation: "The generated draft failed citation validation."
};
let examples;
let current;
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

function populate() {
  const example = examples[byId("example").value];
  for (const id of inputIds) {
    const field = byId(id);
    if (field.type === "checkbox") field.checked = Boolean(example[id]);
    else field.value = example[id];
  }
}

function details(label, value, node) {
  const item = child("div", "", node);
  child("dt", label, item);
  child("dd", value, item);
}

function render(value) {
  current = value;
  byId("result").hidden = false;
  byId("empty").hidden = true;
  byId("phase").hidden = false;
  byId("phase").textContent = ({
    awaiting_review: "Awaiting review", approve: "Brief approved", defer: "Case deferred"
  })[value.phase] || value.phase;
  const overview = byId("overview");
  overview.replaceChildren();
  details("Case", value.id.slice(0, 8), overview);
  details("Revision", String(value.revision), overview);
  details("Suggested queue", value.brief.queue || "Manual triage", overview);
  details("Suggested procedure", value.brief.suggested_action?.replaceAll("_", " ") || "Manual review", overview);
  const sources = byId("sources");
  sources.replaceChildren();
  if (value.brief.reason) child("p", reasons[value.brief.reason], sources);
  for (const source of value.evidence) {
    const article = child("article", "", sources);
    child("strong", source.title, article);
    child("small", `${source.id} · From ${source.from_date} · Fictional procedure`, article);
    child("p", source.text, article);
  }
  const note = byId("model-note");
  note.hidden = !value.brief.review_note;
  note.textContent = value.brief.review_note ? `Draft note · ${value.brief.review_note}` : "";
  byId("review-form").hidden = value.phase !== "awaiting_review";
  byId("review-form").querySelector('[value="approve"]').disabled = value.brief.status !== "ready_for_review";
  byId("review-form").querySelector('[value="revise"]').disabled = value.revision >= 3;
  byId("note").value = "";
  byId("audit").hidden = !value.history.length;
  const history = byId("history");
  history.replaceChildren();
  for (const event of value.history) {
    child("li", `Revision ${event.expected_revision} · ${event.decision} · ${event.actor} · ${event.note}`, history);
  }
}

async function refreshCases() {
  const { ids } = await request("/api/cases");
  const saved = byId("saved");
  saved.replaceChildren(new Option("Select a case", ""));
  for (const id of ids) saved.add(new Option(id.slice(0, 8), id));
  if (current) saved.value = current.id;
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
    if (current) {
      byId("review-form").querySelector('[value="approve"]').disabled = current.brief.status !== "ready_for_review";
      byId("review-form").querySelector('[value="revise"]').disabled = current.revision >= 3;
    }
  }
}

byId("case-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(event.submitter, async () => {
    const data = Object.fromEntries(inputIds.map((id) => {
      const field = byId(id);
      const value = field.type === "checkbox" ? field.checked
        : field.type === "number" ? field.valueAsNumber : field.value;
      return [id, value];
    }));
    const encoded = JSON.stringify(data);
    if (pendingIntake?.encoded !== encoded) pendingIntake = { id: crypto.randomUUID(), encoded };
    render(await request(`/api/cases/${pendingIntake.id}`, "PUT", data));
    pendingIntake = null;
    await refreshCases();
  });
});

byId("review-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(event.submitter, async () => {
    const data = {
      expected_revision: current.revision, decision: event.submitter.value,
      note: byId("note").value
    };
    const fingerprint = current.id + JSON.stringify(data);
    if (pendingReview?.fingerprint !== fingerprint) {
      pendingReview = { fingerprint, operation_id: crypto.randomUUID() };
    }
    render(await request(`/api/cases/${current.id}/review`, "POST", {
      ...data, operation_id: pendingReview.operation_id
    }));
    pendingReview = null;
  });
});

byId("example").addEventListener("change", populate);
byId("saved").addEventListener("change", (event) => {
  if (event.target.value) run(null, async () => render(await request(`/api/cases/${event.target.value}`)));
});
run(null, async () => {
  examples = await request("/api/examples");
  populate();
  await refreshCases();
});
