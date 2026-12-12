# Azure Service Principal Secret Expiry Automation
## End-to-End Documentation & Management Presentation Guide

> **Purpose:** Replace manual Excel-based tracking of ~500 Azure service principal secrets with an automated, auditable expiry alert and ticketing process.

---

## 1. Executive Summary

| Item | Detail |
|------|--------|
| **Problem** | ~500 service principal secrets tracked in Excel; manual checks miss expiries → outages & security risk |
| **Solution** | Automated discovery via Microsoft Graph + scheduled alerts (15/7/2 days) + auto ticket (ServiceNow/Jira/GitHub) |
| **Scope** | Notification & ticketing (default); automatic rotation available opt-in |
| **Outcome** | Zero missed expiries, zero duplicate tickets, full audit trail, ~hours/week saved |
| **Deployment** | Azure Functions (serverless, consumption plan) — low cost, no VMs |

**One-line pitch:** *"We never miss a secret expiry again — and every expiring secret gets exactly one ticket, automatically."*

---

## 2. Business Value (for Management)

- **Risk reduction:** Eliminates outage-causing expired secrets (a top cause of production incidents).
- **Security posture:** Reduces window where expired/weak secrets linger; owner accountability.
- **Compliance/audit:** Every notification + ticket persisted in SQLite/Azure Table with timestamps.
- **Cost:** Consumption-plan Azure Function ≈ pennies/month; no dedicated infra.
- **Efficiency:** Removes manual Excel reconciliation (~X hours/week per team).
- **Scalability:** Handles 500+ secrets; Graph pagination supports thousands.

---

## 3. Problem Statement

- Secrets scattered across app registrations & enterprise apps.
- Manual Excel: stale data, no owner, no SLA, duplicate/missed tickets.
- No single source of truth; expiry dates drift.
- Reactive firefighting instead of proactive renewal.

---

## 4. Solution Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     Azure Function (Timer)                      │
│                   Daily 06:00 UTC (cron)                        │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  Microsoft Graph API  (/applications, /servicePrincipals)        │
│  → passwordCredentials (keyId, displayName, endDateTime)        │
│  → owners (displayName, mail)                                   │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  Expiry Engine                                                  │
│  • Filter: 0..15 days to expiry                                 │
│  • Thresholds: 15 / 7 / 2 days                                  │
│  • Catch-up for missed runs                                     │
└──────┬──────────────────────────────┬───────────────────────────┘
       │                              │
       ▼                              ▼
┌──────────────┐              ┌──────────────────────────────┐
│  Notifier    │              │  Ticketing (pluggable)       │
│  • Teams     │              │  • ServiceNow (default)      │
│  • Email     │              │  • Jira / GitHub / ADO       │
│  payload:    │              │  • Local (demo)              │
│  app, secret │              │  one ticket per secret       │
│  id, expiry, │              │  (dedup via state store)     │
│  owner       │              └──────────────┬───────────────┘
└──────────────┘                             │
                                             ▼
                              ┌──────────────────────────────┐
                              │  State Store (dedup)         │
                              │  • Azure Table (prod)        │
                              │  • SQLite (local/demo)       │
                              │  notified[] + ticket_id       │
                              └──────────────────────────────┘
```

### Component map (files)

| File | Responsibility |
|------|----------------|
| `src/azure_graph.py` | Graph enumeration, pagination, owners, mock data |
| `src/models.py` | SecretRecord, threshold logic (15/7/2) |
| `src/main.py` | Orchestration: enumerate → filter → notify → ticket → persist |
| `src/notifier.py` | Teams webhook + SMTP email payloads |
| `src/ticketing.py` | Adapters: local, GitHub, ADO, Jira, ServiceNow |
| `src/state_store.py` | Dedup persistence (SQLite / Azure Table) |
| `src/config.py` | YAML + `${ENV}` substitution |
| `azure_function/function_app.py` | Timer trigger entry point |
| `config.yaml` | Thresholds, channels, adapter selection |
| `tests/` | 8 unit tests (state, thresholds) |

---

## 5. Functional Requirements Coverage

| # | Requirement | Status | How |
|---|-------------|--------|-----|
| 1 | Auto-identify expiry of every SP secret, no Excel | ✅ | Microsoft Graph `/applications` & `/servicePrincipals` `passwordCredentials.endDateTime` |
| 2 | Notify 15 / 7 / 2 days before expiry | ✅ | `thresholds_to_notify()` with catch-up for missed runs |
| 3 | Notify team (Teams/email) with app name, secret ID, expiry, owner | ✅ | `notifier.py` MessageCard + email body |
| 4 | Auto-raise ticket at same time as notification | ✅ | `ticketing.py` called per expiring secret |
| 5 | Only one ticket per expiring secret | ✅ | `state_store` keyed by `(source, resourceId, keyId)`; COALESCE prevents overwrite |
| Out→In | Automatic rotation | ✅ (opt-in) | `src/rotation.py`; creates new secret, stores in Key Vault, notifies success; old secret kept by default |

---

## 6. Data Flow (per run)

1. Timer fires (daily).
2. Load config + env.
3. Acquire Graph token (client secret or managed identity).
4. Paginate applications & service principals; collect `passwordCredentials`.
5. Resolve owners per resource.
6. For each secret with `0 ≤ days ≤ 15`:
   - Compute fired thresholds (catch-up).
   - If any fired → add to notification batch.
   - If no ticket yet → create ticket (adapter) and persist id.
   - Persist notified thresholds.
7. Send one Teams/email batch.
8. Log summary to Application Insights.

---

## 7. Deduplication Design (key for "no duplicates")

- **UID key:** `source:objectId:keyId` — stable across runs, survives renames.
- **State table columns:** `uid (PK)`, `ticket_id`, `ticket_raised_at`, `notified_thresholds[]`.
- **Ticket insert:** `COALESCE(existing, new)` — second call never overwrites.
- **Notification:** threshold added to set only after successful send; re-run same day is a no-op.
- **Catch-up:** if a run is missed, next run fires all unnotified thresholds (no silent gaps).

---

## 8. Security & Compliance

- **Auth:** Service principal with least privilege (`Application.Read.All`, `Directory.Read.All`); optional managed identity (no secret in config).
- **Secrets:** never logged; only metadata (app name, keyId, expiry, owner) in notifications.
- **Transport:** HTTPS to Graph, Teams webhook, ticketing APIs.
- **Audit:** state store retains ticket id + raised timestamp; tickets themselves are the record.
- **No rotation:** solution cannot modify secrets (read-only Graph scope).

---

## 9. Deployment Options

### A. Azure Functions (recommended for sprint)
- Consumption plan, Python 3.11, timer trigger `0 0 6 * * *`.
- App settings hold creds; `config.yaml` sets `state.backend: azure_table`.
- Deploy: `func azure functionapp publish <app>`.

### B. GitHub Actions (already included)
- Daily cron `0 6 * * *`; commits `data/state.db` back for dedup persistence.

### C. Azure Automation / cron on VM
- `python run.py` via cron; mount persistent volume for `data/state.db`.

---

## 10. Demo Script (5 minutes, no Azure creds needed)

```powershell
# 1. Safe preview
python run.py --mock --dry-run

# 2. Real ticket creation (local adapter)
Remove-Item -Recurse -Force data
python run.py --mock
# → open data/tickets.json (3 tickets with all required fields)

# 3. Dedup proof
python run.py --mock
# → "no new notifications", "tickets raised: 0"

# 4. Tests
python -m pytest
```

**Talking points while demoing:**
- "This is sample data standing in for your 500 secrets."
- "First run created 3 tickets; second run created zero — that's the dedup guarantee."
- "Each ticket carries app name, secret ID, expiry date, owner — exactly the requirement."

---

## 11. Configuration Reference

```yaml
azure: { tenant_id, client_id, client_secret, use_managed_identity }
thresholds_days: [15, 7, 2]
notification: { teams_webhook_url, email: {enabled, smtp_*, to_addresses} }
ticketing: { adapter: local|github|azure_devops|jira|servicenow, ... }
state: { backend: sqlite|azure_table, db_path, connection_string, table_name }
dry_run: false
mock: false
```

---

## 12. Cost & Capacity

- **Runtime:** ~1–2 min for 500 secrets (Graph calls + owners).
- **Azure Function Consumption:** ≈ $0–$2/month at daily cadence.
- **Storage:** Azure Table ≈ cents/month.
- **Scaling:** Graph pagination (`$top=999`, `@odata.nextLink`) supports 10k+ secrets.

---

## 13. Risks & Mitigations

| Risk | Mitigation |
|------|------------|
| State lost → duplicate tickets | Azure Table persistence; git-commit fallback in CI |
| Missing owner in Graph | Falls back to "Unknown"; flagged in notification |
| Graph throttling (429) | Retry-After handling in `_get` |
| Secrets without expiry date | Skipped (logged) |
| Missed run | Catch-up fires all pending thresholds |

---

## 14. Roadmap (post-sprint, optional)

- Managed identity (remove client secret).
- Certificate (`keyCredentials`) expiry tracking.
- Teams Adaptive Card with "Renew" deep-link.
- Multi-tenant support.
- Owner auto-notify (per-owner DM) in addition to team channel.

---

## 15. FAQ (for Q&A)

**Q: Does it rotate secrets?** Yes, opt-in (`rotation.enabled: true`). It creates a new secret, stores the value in Azure Key Vault, and sends a "rotated successfully" message (value never sent over Teams/email). Old secret is kept by default for a grace period.

**Q: Can it create duplicate tickets if run twice?** No — state store guarantees one per `uid`.

**Q: What if a secret is renewed (new keyId)?** New uid → new ticket; old uid stays closed in state.

**Q: How do we test without Azure?** `--mock` flag uses sample data; `--dry-run` hits Graph but changes nothing.

**Q: Who owns the on-call?** Function runs unattended; failures surface in Application Insights.

---

*Prepared for management review. All code, tests (8 passing), and deployment artifacts are in the repository.*