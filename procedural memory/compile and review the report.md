---
title: Compile And Review The Report
summary: Merge worker outputs into a single markdown report with deduplicated sources.
status: active
read_when: Workers finished and you need the final compiled output.
---

# Compile And Review The Report

The report compiler reads all worker JSONs from the run's `workers/` directory, assembles them into a single markdown document organized by subtopic, and deduplicates source URLs into a numbered references section at the bottom.

**Print latest report (already compiled during `run`):**
```bash
./research report
```

**Force rebuild from worker artifacts:**
```bash
./research report --run-dir /path/to/run --rebuild
```

**Export as JSON (for downstream processing):**
```bash
./research report --format json
```

After reviewing the report, check two things before presenting to the user:

1. **Source coverage** — does the Sources section at the bottom contain titled links and URLs? If it says "No sources captured," the response returned sparse citation metadata. See [[handle sparse citation urls]] for current recovery steps.

2. **Subtopic quality** — are any sections thin or repetitive? If a worker produced weak output, you can re-run that specific subtopic by editing the plan to contain only that subtopic and running again, then manually merging the improved worker JSON back.

The compiled `report.md` and `report.json` are saved in the run directory alongside the worker artifacts, making each run fully self-contained and reproducible.
