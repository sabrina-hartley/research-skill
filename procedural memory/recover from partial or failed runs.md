---
title: Recover From Partial Or Failed Runs
summary: Diagnose and fix partial worker failures without rerunning the entire research session.
status: active
read_when: A run completed with some workers failed, or all workers failed.
---

# Recover From Partial Or Failed Runs

When a run finishes with failures, the CLI reports the count and exits with a specific code:

- **`RESEARCH_ERROR[7]`** — partial success. Some workers completed, others failed. The report is still compiled from successful workers.
- **`RESEARCH_ERROR[8]`** — all workers failed. No report generated.
- **`RESEARCH_ERROR[7]` + message `Run interrupted by SIGTERM|SIGINT`** — execution was interrupted, but the CLI attempted artifact recovery. Check the printed run directory and report path.

**Step 1: Inspect what failed.**

Use [[inspect individual worker outputs]] to see which subtopics failed and why:

```bash
./research inspect --run-dir /path/to/run
```

Each failed worker JSON contains `error` and `error_code` fields. Common causes:

- **Timeout (`RESEARCH_ERROR[4]` / `RESEARCH_ERROR[10]`)** — reduce `--workers` count to lower concurrency, or increase `--timeout`.
- **Auth (`RESEARCH_ERROR[3]`)** — API key expired or missing. Re-run [[verify api auth and connectivity]].
- **API error (`RESEARCH_ERROR[5]`)** — transient provider/API failure. Usually resolves on retry.

**Step 2: Retry failed subtopics only.**

Extract the failed subtopic(s) from the plan, create a mini plan JSON with just those items, and run with `--plan`. Merge the resulting worker JSON back into the original run's `workers/` directory, then [[compile and review the report]] with `--rebuild` to incorporate the new results.

**Step 3: If all workers failed,** start with `doctor --network` to confirm connectivity, then retry the full run with reduced concurrency (`--workers 3`) and lighter model (`--model sonar`).

**Step 4: If interrupted by `SIGTERM` or `chat.abort`,** treat the run as potentially recoverable:

1. Open the run directory shown in the error message.
2. Inspect `progress.json` and `workers/*.json` to confirm what completed.
3. If `report.md` exists, present that recovered report.
4. If no report exists but worker artifacts do, rebuild with:

```bash
./research report --run-dir /path/to/run --rebuild
```
