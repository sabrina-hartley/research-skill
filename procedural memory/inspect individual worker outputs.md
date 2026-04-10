---
title: Inspect Individual Worker Outputs
summary: Examine specific worker results for debugging, quality review, or selective reuse.
status: active
read_when: You need to see what a specific worker produced, or diagnose a failure.
---

# Inspect Individual Worker Outputs

The `inspect` command reads the worker JSON files from a run's `workers/` directory and presents them in human or machine-readable format.

**List all workers with summary stats:**
```bash
./research inspect
```

This shows each worker's ID, status, elapsed time, character count, source count, and title — enough to spot weak or failed entries at a glance.

**Inspect a specific worker by ID:**
```bash
./research inspect --worker 3
```

This prints the full content of that worker's research output, including citations count and any error messages for failed workers.

**JSON output for scripting:**
```bash
./research inspect --json
./research inspect --worker 3 --json
```

Worker files are named `01_slugified-title.json` in the `workers/` directory. Each contains: `worker_id`, `title`, `question`, `why_it_matters`, `status`, `elapsed_seconds`, `model`, `content` (the research markdown), `citations` (URL list), and timestamps.

Use this to verify quality before presenting results, or to identify which subtopics need re-running after a [[recover from partial or failed runs]] situation.
