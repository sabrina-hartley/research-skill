---
title: Generate A Subtopic Plan
summary: Break one broad topic into focused subtopics with research questions and priority rankings.
status: active
read_when: You need to decompose a research topic into parallel-ready subtopics.
---

# Generate A Subtopic Plan

The planner asks Perplexity to decompose a topic into subtopics, each with a `title`, `question`, `why_it_matters`, and `priority` ranking.

```bash
./research plan "TOPIC" --depth medium --subtopics 6
```

**Depth controls subtopic specificity:**
- `shallow` — 3-4 broad subtopics, fast planning. Good for quick surveys.
- `medium` — 5-6 balanced subtopics. Default and usually sufficient.
- `deep` — 7-8+ granular subtopics. Use for complex, multi-faceted topics.

After planning, review the output JSON. Each subtopic should have a **specific research question** — not a section label. If any subtopic is too vague (e.g., "Overview" or "General trends"), either rerun with a more scoped topic (see [[scope the topic before planning]]) or manually edit the `plan.json` before passing it to [[run parallel workers against a plan]].

The plan is saved to `data/runs/<timestamp>_<slug>/plan.json`. You can also skip standalone planning entirely — `research run "TOPIC"` generates a plan inline before executing workers.

The planner uses `sonar` by default (fast, cheap). Override with `--model sonar-pro` if the topic is complex enough to need better decomposition.
