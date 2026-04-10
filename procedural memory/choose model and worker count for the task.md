---
title: Choose Model And Worker Count For The Task
summary: Match model tier and concurrency to topic complexity and urgency.
status: active
read_when: Deciding which model and how many workers to use for a research run.
---

# Choose Model And Worker Count For The Task

The research CLI uses two models: one for planning (decomposing the topic) and one for workers (researching each subtopic). These can be set independently.

**Planning model (`--plan-model`):**
- `sonar` (default) — fast decomposition, sufficient for most topics.
- `sonar-pro` — use when the topic is complex enough that subtopic generation itself needs deeper reasoning (e.g., regulatory frameworks, multi-stakeholder analysis).

**Worker model (`--model`):**
- `sonar-pro` (default) — good balance of depth, evidence quality, and speed. Handles most topics well.
- `sonar` — faster and cheaper, but shallower. Use for quick surveys or when you need speed over depth.
- `sonar-reasoning-pro` — strongest reasoning, but slowest and most expensive. Reserve for topics requiring analytical rigor: legal analysis, technical architecture comparisons, financial modeling research.

**Worker count (`--workers`):**
- **3-4** — conservative. Use when rate limits are a concern or API/provider reliability is variable.
- **5** (default) — handles 6 subtopics well with one worker queued.
- **6-8** — match to subtopic count for deep plans. Watch for timeouts under high concurrency.

A typical run: `--plan-model sonar --model sonar-pro --workers 5 --subtopics 6`. Scale up only when the plan reveals genuine complexity after reviewing [[generate a subtopic plan]] output.
