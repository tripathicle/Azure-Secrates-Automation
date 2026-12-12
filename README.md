# Azure Service Principal Secret Expiry Alert Automation

Replaces manual Excel tracking with automated discovery, notification and ticketing.

## What it does
- Discovers every service principal / app registration secret via Microsoft Graph (no Excel).
- Notifies the team (Teams webhook and/or email) 15, 7 and 2 days before expiry, including app name, secret ID, expiry date and owner.
- Raises one ticket per expiring secret (deduplicated via local SQLite state).
- Automatic rotation is available opt-in (`rotation.enabled: true` in config.yaml); off by default.

## Setup
1. `pip install -r requirements.txt`
2. Copy `.env.example` to `.env` and fill Azure AD credentials (service principal with `Application.Read.All`, `Directory.Read.All`).
3. Edit `config.yaml` (thresholds, notification channels, ticketing adapter).
4. Run: `python run.py` (or `python run.py --dry-run`, `python run.py --mock`).

## Ticketing adapters
Configured via `ticketing.adapter`: `local` (default), `github`, `azure_devops`, `jira`, `servicenow`.

## Scheduling
See `.github/workflows/secret-expiry-alert.yml` (daily cron). Ensure `data/state.db` is persisted between runs to avoid duplicate tickets.

## Tests
`python -m pytest`
