# Evaluation

Run `uv run python -m payment_review.evaluate --out /tmp/results.json`. The classifier fits 320 seeded synthetic examples and is evaluated on 160 examples from a different seed and alternate intake wording. The generator’s underlying class-conditional distributions are shared. Results describe synthetic routing behaviour, including the rules baseline’s abstentions. They do not predict performance on real payments.

The review suite has 60 fixed fixtures. It covers 36 routine cases, 10 with conflicting policy, seven outside the corpus date coverage and seven with conflicting intake signals. Within groups, dates, wording and case attributes vary. Fixtures share a small policy corpus. Exact citation and escalation labels come from the expected fixture behaviour. This is a regression and comparative benchmark. It is not a blinded human study.

- **Single-pass** uses one routing and retrieval attempt and validates citations.
- **Guarded flat** uses the same policy coverage, conflict and triage checks as the graph.
- **LangGraph** uses those checks and persists the analyst handoff. Timing includes database intake, graph execution and checkpoint writes through the interrupt. The comparable flat rows do not write checkpoints. The benchmark does not include network, reviewer time or hosted load.

[Recorded JSON](../eval/offline-results.json)

## Live evaluation protocol

After private staging has a working Vertex identity, use the same cases and record the commit, model IDs, provider mode, corpus digest, region and request concurrency. Record p50/p95 for cold and warm runs separately. Collect input/output tokens, billable request counts and Cloud Billing exports. Any cost based on published unit prices is an estimate.

For each generated note, split material assertions and mark each as supported, contradicted or unsupported using the selected source. Track support rate and incorrect ready-brief count. Record escalation recall and false escalation on answerable cases. Preserve failures and their source passages with synthetic identifiers. Run the same suite three times before making claims about variance. Suggested initial gates are zero unsupported material claims in ready briefs in the reviewed sample, at least 90% escalation recall, and passing restart/resume and duplicate-review checks.

The model card applies only to the routing baseline. Features are channel, posting status, elapsed time, retries and three reported exception signals. It excludes description text and amount. Synthetic labels and decision thresholds have not been calibrated on live payments. The workflow gives priority to clear rules and holds conflicting intake for manual triage.
