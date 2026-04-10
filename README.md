# Research skill

Parallel, citation-aware research workflows using the [Perplexity Sonar](https://docs.perplexity.ai/) chat completions API. A planner breaks a topic into subtopics, workers run concurrently, and outputs merge into a single Markdown report with sources.

This repository is self-contained: clone it, add a Python virtual environment, set your API key, and run `./research` from the repository root.

## Requirements

- Python 3.10 or newer (3.11+ recommended)
- Network access to `api.perplexity.ai`
- A [Perplexity API key](https://www.perplexity.ai/settings/api)

Optional:

- [1Password CLI](https://developer.1password.com/docs/cli/) (`op`) if you want to resolve `PERPLEXITY_API_KEY` from vault items instead of exporting it in the shell.

## Quick start

```bash
cd research-skill
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export PERPLEXITY_API_KEY="your-key"
chmod +x ./research
./research doctor --network
```

The `./research` wrapper creates the venv and installs dependencies automatically when you first run a command that needs them (for example `run`). Doctor and list work without a venv.

## Common commands

| Command | Purpose |
| --- | --- |
| `./research doctor` | Local checks (Python, writable `data/runs/`, key resolution). |
| `./research doctor --network` | Above plus a live API round-trip. |
| `./research plan "Your topic" --depth medium --subtopics 6` | Generate a subtopic plan JSON. |
| `./research run "Your topic" --workers 5 --model sonar-pro` | Plan and execute workers, then compile `report.md`. |
| `./research list` | List prior runs under `data/runs/`. |
| `./research --help` | Full CLI help. |

Run artifacts live under `data/runs/<timestamp>_<slug>/` (gitignored except `.gitkeep`). Share the repository without copying run folders; each collaborator generates their own outputs locally.

## Agent integration

`SKILL.md` and the `procedural memory/` directory are written for AI agents (Cursor, Codex, Claude Code, and similar) that can follow linked playbooks. Point your agent configuration at this folder or copy it into your skills tree.

## Security

- Never commit API keys or run outputs that contain sensitive client data.
- `data/runs/` is ignored by git except `.gitkeep`; keep it that way.

## License

MIT — see `LICENSE`.
