# CLAUDE.md

Before performing **any** implementation in this repository, Claude Code must:

1. Read and follow **`AGENT.md`** — project context, standards, security guardrails, definition of done.
2. Read and follow **`ARCHITECTURE.md`** — service boundaries, data ownership, API contracts, workflows.
3. For any frontend-related task (anything under `frontend/`), read and follow **`.claude/frontend/skills.md`** first.
4. Use **`HARNESS.md`** to run, test and validate; update **`TASKS.md`** after each major task.

Key reminders:
- Native execution on this host: Uvicorn + one SQLite DB per service (Docker is unavailable here — no virtualization). Do not touch the host's PostgreSQL installation.
- Windows / PowerShell commands only (`scripts/*.ps1`).
- Never hardcode secrets, never commit `.env`, never push to a remote or deploy without explicit approval.
- Never bypass failing tests or report success without actually running the tests.
