---
title: Verify API Auth And Connectivity
summary: Confirm API key is present and direct Perplexity API calls succeed before committing to a run.
status: active
read_when: Starting a research session or diagnosing auth failures.
---

# Verify API Auth And Connectivity

Run the doctor command with network validation before any research session that matters:

```bash
./research doctor --network
```

This checks four things in order:
1. Python and `requests` dependency are available.
2. `data/runs/` directory exists and is writable.
3. API key resolution works (`PERPLEXITY_API_KEY` env first, then 1Password via `op://Automation/Perplexity API Credentials/credential`, with deprecated `AI_GATEWAY_API_KEY` fallback).
4. A live round-trip to Perplexity Sonar succeeds.

If the API key is missing, the doctor will report `[FAIL] perplexity_api_key: missing`. Set `PERPLEXITY_API_KEY` in your environment, or configure the 1Password CLI (`op`) with the vault paths documented in the repository README, then retry.

If network validation fails while the key is present, retry with `--model sonar` (the lightest model) to distinguish general connectivity problems from model-specific issues.

Only proceed to [[generate a subtopic plan]] after doctor returns no `[FAIL]` checks.
