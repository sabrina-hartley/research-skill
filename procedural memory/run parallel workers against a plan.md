---
title: Run Parallel Workers Against A Plan
summary: Execute concurrent Sonar queries for each subtopic and track progress in real time.
status: active
read_when: Plan exists and you are ready to execute the research run.
---

# Run Parallel Workers Against A Plan

Workers execute each subtopic concurrently. Each worker sends the subtopic's question to Perplexity Sonar and writes structured markdown (key findings, evidence, implications, open questions) plus any captured citations to a JSON file in the run's `workers/` directory.

**From a fresh topic (plan + run in one step):**
```bash
./research run "TOPIC" --workers 5 --model sonar-pro
```

**From an existing plan:**
```bash
./research run --plan /path/to/plan.json --workers 5
```

**Worker count guidance:**
- 3-4 workers for light topics or when API rate limits are a concern.
- 5 workers is the default and handles most topics well.
- 6-8 workers for deep plans with 8+ subtopics, but watch for `RESEARCH_ERROR[4]` (timeout) or `RESEARCH_ERROR[10]` (retry exhaustion) under load.

During execution, the CLI prints a progress bar to stderr. For agent polling, use:
```bash
./research status --json
```

When all workers complete, the CLI auto-compiles the report and prints it to stdout. The run directory contains `plan.json`, `manifest.json`, `progress.json`, individual worker JSONs in `workers/`, and the final `report.md` + `report.json`.

If some workers fail, see [[recover from partial or failed runs]]. After completion, review the report via [[compile and review the report]].
