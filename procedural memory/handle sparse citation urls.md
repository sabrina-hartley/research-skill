---
title: Handle Sparse Citation URLs
summary: Recover when a report section has bracket references but weak or missing source metadata.
status: active
read_when: Report shows "No sources captured" or workers return little citation/search_result metadata.
---

# Handle Sparse Citation URLs

Direct Perplexity API calls now return two source fields:

1. `citations` — ordered URL array (maps to bracket refs like `[1][2]`)
2. `search_results` — richer metadata (`title`, `url`, `date`, `snippet`, etc.)

The research CLI captures both in each worker JSON and compiles a deduplicated Sources section. If source quality is still sparse, use this checklist.

## Step 1: Confirm raw worker payload quality

Inspect affected workers:

```bash
./research inspect --run-dir /path/to/run --json
```

Look for:
- empty `citations`
- empty `search_results`
- very short output that may indicate a low-context search

## Step 2: Retry with better retrieval conditions

For the weak subtopic(s), rerun a mini-plan with:
- lower concurrency (`--workers 3`)
- longer timeout (`--timeout 180`)
- stronger model (`--model sonar-pro` or `sonar-reasoning-pro` for analytical topics)

Then rebuild:

```bash
./research report --run-dir /path/to/run --rebuild
```

## Step 3: Manual recovery when citations remain sparse

If a critical claim still lacks URL coverage, use targeted `web_search` for that claim and append corroborating links in the final deliverable notes.

This should be the exception path, not the default path.
