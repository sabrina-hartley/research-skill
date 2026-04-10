---
name: research
description: Plan and run parallel Perplexity Sonar research jobs through the direct Perplexity API, then compile source-backed reports.
title: Research
summary: Router for multi-worker research planning, execution, progress tracking, and report assembly.
status: active
read_when: User asks for deep research, concurrent subtopic analysis, or source-backed synthesis at scale. Also triggered by "research XX" shortcut.
---

> Procedural playbooks live in `procedural memory/` at the repository root.

# Research

This skill breaks a broad topic into focused subtopics, runs them concurrently through Perplexity Sonar, and compiles a single source-backed report. Use it whenever Taylor says "research XX" or when a question needs both breadth and rigor beyond a simple web search.

**Node count:** 9

## Ruthless Defaults (Do This First)

Before any research run, validate the environment by [[procedural memory/verify api auth and connectivity]]. If this is a high-stakes or unfamiliar topic, [[procedural memory/scope the topic before planning]] to avoid wasted workers on vague subtopics.

Then follow the default flow:

1. [[procedural memory/generate a subtopic plan]] — break the topic into 4–8 focused research questions.
2. [[procedural memory/run parallel workers against a plan]] — execute concurrently, monitor progress.
3. [[procedural memory/compile and review the report]] — merge worker outputs, verify source coverage.

If anything fails mid-run, go to [[procedural memory/recover from partial or failed runs]] before retrying blindly.

Do not declare completion until the report is compiled and you have confirmed whether sources were captured (see [[procedural memory/handle sparse citation urls]]).

## Choosing Depth and Scale

Not every question needs 8 subtopics and `sonar-pro`. For quick factual lookups, a single `web_search` call is faster and cheaper. Use this skill when the topic has multiple angles that benefit from parallel coverage — competitor landscapes, multi-factor buying decisions, regulatory research, industry trend analysis.

If the topic is narrow enough for one query, skip this skill and use a single web search or browser lookup instead. If you are unsure, start with `--depth shallow --subtopics 4` and scale up only if the plan reveals genuine complexity.

## Model Selection

For detailed guidance on matching models and concurrency to the task, see [[procedural memory/choose model and worker count for the task]]. The short version: `sonar` for planning, `sonar-pro` for workers, scale up to `sonar-reasoning-pro` only for heavy analytical topics.

## Inspecting and Resuming Runs

After a run completes (or partially fails), use [[procedural memory/inspect individual worker outputs]] to examine specific subtopics without re-reading the full report. Use `research list` to find past runs by topic and timestamp.

If the report needs to be regenerated from existing worker artifacts (e.g., after manually editing a worker JSON), [[procedural memory/compile and review the report]] with `--rebuild`.

## Known Limitations

Direct Perplexity API responses now include both `citations` and `search_results`, so source capture is substantially more reliable. In rare edge cases, a response can still return sparse citation metadata; when that happens, review [[procedural memory/handle sparse citation urls]] for recovery guidance and verification steps.

## Pairing With Other Tools

- For simple single-query lookups or site verification, use a lightweight search or browser tool instead of this pipeline.
- For API keys, prefer `PERPLEXITY_API_KEY` in the environment; optional 1Password CLI integration is described in `README.md`.
- To capture research findings in an issue tracker, paste or automate from the generated `report.md` in each run directory.
