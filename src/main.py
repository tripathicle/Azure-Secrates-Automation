"""Main orchestration: enumerate, filter expiring, notify, raise tickets (dedup)."""
from __future__ import annotations

import os
from datetime import datetime, timezone

from .azure_graph import enumerate_secrets, mock_secrets
from .rotation import rotate_secret
from .config import load_config
from .models import ThresholdResult, thresholds_to_notify
from .notifier import notify, send_rotation_success
from .state_store import StateStore, build_state_store
from .ticketing import build_adapter

MAX_DAYS_DEFAULT = 15


def run(config_path: str = "config.yaml", dry_run: bool = False, mock: bool = False):
    cfg = load_config(config_path)
    if dry_run:
        cfg["dry_run"] = True

    thresholds = sorted(cfg.get("thresholds_days", [15, 7, 2]), reverse=True)
    max_days = max(thresholds) if thresholds else 15

    store = build_state_store(cfg)
    adapter = build_adapter(cfg)

    print("[info] enumerating service principal secrets from Azure AD...")
    if mock or cfg.get("mock"):
        secrets = mock_secrets()
    else:
        secrets = enumerate_secrets(cfg)
    print(f"[info] found {len(secrets)} secret(s)")

    # filter to expiring within window (and not already expired long ago)
    expiring = [s for s in secrets if 0 <= s.days_until_expiry <= max_days or (s.days_until_expiry < 0 and s.days_until_expiry >= -7)]
    # focus on future expiry within window
    expiring = [s for s in secrets if 0 <= s.days_until_expiry <= max_days]
    print(f"[info] {len(expiring)} secret(s) expiring within {max_days} days")

    to_notify: list[ThresholdResult] = []
    tickets_raised = 0
    for s in expiring:
        already = store.get_notified(s.uid)
        fire = thresholds_to_notify(s.days_until_expiry, already, thresholds)
        if not fire:
            continue
        # use the most urgent (smallest) fired threshold for the alert label
        thr = min(fire)
        to_notify.append(ThresholdResult(secret=s, threshold=thr, days_remaining=s.days_until_expiry))

        # ticket: once per secret
        if not store.ticket_raised(s.uid):
            if not cfg.get("dry_run"):
                try:
                    tid = adapter.create_ticket(s, thr, s.days_until_expiry)
                    store.record_ticket(s.uid, tid)
                    tickets_raised += 1
                    print(f"[ticket] raised {tid} for {s.app_name} / {s.secret_id}")
                except Exception as e:
                    print(f"[warn] ticket creation failed for {s.uid}: {e}")
            else:
                print(f"[dry-run] would raise ticket for {s.app_name} / {s.secret_id}")
                store.record_ticket(s.uid, "DRY-RUN")
                tickets_raised += 1

        store.record_notification(s.uid, fire)

    # group notifications: send per-threshold batches? Send all in one message but include threshold per item.
    if to_notify:
        if not cfg.get("dry_run"):
            res = notify(cfg.get("notification", {}), to_notify)
            print(f"[info] notification result: {res}")
        else:
            print(f"[dry-run] would notify {len(to_notify)} item(s)")
    else:
        print("[info] no new notifications to send")

    # Optional automatic rotation (opt-in)
    rotated = []
    if (cfg.get("rotation") or {}).get("enabled"):
        for s in expiring:
            if cfg.get("dry_run"):
                print(f"[dry-run] would rotate {s.app_name} / {s.secret_id}")
                continue
            r = rotate_secret(cfg, s, store)
            if r:
                rotated.append(r)
                print(f"[rotate] {r['app_name']}: {r['old_secret_id']} -> {r['new_secret_id']}")
        if rotated and not cfg.get("dry_run"):
            rres = send_rotation_success(cfg, rotated)
            print(f"[info] rotation notify result: {rres}")

    print(f"[done] tickets raised this run: {tickets_raised}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--mock", action="store_true")
    args = ap.parse_args()
    run(args.config, dry_run=args.dry_run, mock=args.mock)