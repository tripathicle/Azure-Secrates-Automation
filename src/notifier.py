"""Send expiry notifications via Teams webhook and/or email."""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import List

import requests

from .models import SecretRecord, ThresholdResult


def _teams_payload(results: List[ThresholdResult]) -> dict:
    facts = []
    for tr in results:
        s = tr.secret
        facts.append({
            "title": s.app_name,
            "value": (
                f"Secret ID: {s.secret_id}\n"
                f"Expiry: {s.expiry_date.date().isoformat()} ({tr.days_remaining} days)\n"
                f"Owner: {s.owner}"
            ),
        })
    return {
        "@type": "MessageCard",
        "@context": "http://schema.org/extensions",
        "summary": f"{len(results)} service principal secret(s) expiring soon",
        "themeColor": "FF0000",
        "title": "Azure Service Principal Secret Expiry Alert",
        "text": f"{len(results)} secret(s) expiring within threshold window.",
        "sections": [{"facts": facts}] if facts else [],
    }


def send_teams(webhook_url: str, results: List[ThresholdResult]) -> bool:
    if not webhook_url or not results:
        return False
    r = requests.post(webhook_url, json=_teams_payload(results), timeout=30)
    r.raise_for_status()
    return True


def send_email(cfg: dict, results: List[ThresholdResult]) -> bool:
    ecfg = cfg.get("email", {}) or {}
    if not ecfg.get("enabled"):
        return False
    host = ecfg.get("smtp_host")
    if not host:
        return False
    to_list = [x.strip() for x in str(ecfg.get("to_addresses", "")).split(",") if x.strip()]
    if not to_list:
        return False
    port = int(ecfg.get("smtp_port", 587))
    msg = EmailMessage()
    msg["Subject"] = f"Azure SP Secret Expiry Alert ({len(results)} secret(s))"
    msg["From"] = ecfg.get("from_address")
    msg["To"] = ", ".join(to_list)
    body_lines = ["The following service principal secrets are expiring soon:", ""]
    for tr in results:
        s = tr.secret
        body_lines.append(
            f"- App: {s.app_name} | Secret ID: {s.secret_id} | "
            f"Expiry: {s.expiry_date.date().isoformat()} ({tr.days_remaining} days) | Owner: {s.owner}"
        )
    msg.set_content("\n".join(body_lines))
    with smtplib.SMTP(host, port, timeout=30) as server:
        server.starttls()
        user = ecfg.get("smtp_username")
        pwd = ecfg.get("smtp_password")
        if user:
            server.login(user, pwd)
        server.send_message(msg)
    return True


def send_rotation_success(cfg: dict, results: list) -> dict:
    out = {"teams": False, "email": False}
    if not results:
        return out
    ncfg = cfg.get("notification", {}) or {}
    webhook = ncfg.get("teams_webhook_url")
    payload = {
        "@type": "MessageCard",
        "@context": "http://schema.org/extensions",
        "summary": f"{len(results)} secret(s) rotated successfully",
        "themeColor": "00FF00",
        "title": "Azure Service Principal Secret Rotated Successfully",
        "text": f"{len(results)} secret(s) rotated. New values stored in Key Vault (not shown here).",
        "sections": [{"facts": [
            {"title": r["app_name"],
             "value": (f"Old Secret ID: {r['old_secret_id']}\nNew Secret ID: {r['new_secret_id']}\n"
                       f"New Expiry: {r['new_expiry']}\nOwner: {r['owner']}\n"
                       f"KeyVault: {r.get('key_vault_ref') or 'n/a'}")}
            for r in results
        ]}],
    }
    try:
        if webhook and not str(webhook).startswith("${"):
            resp = requests.post(webhook, json=payload, timeout=30)
            resp.raise_for_status()
            out["teams"] = True
    except Exception as e:
        print(f"[warn] teams rotation notify failed: {e}")
    # email
    ecfg = ncfg.get("email", {}) or {}
    if ecfg.get("enabled"):
        try:
            import smtplib
            from email.message import EmailMessage
            to_list = [x.strip() for x in str(ecfg.get("to_addresses", "")).split(",") if x.strip()]
            if to_list:
                msg = EmailMessage()
                msg["Subject"] = f"Secrets Rotated Successfully ({len(results)})"
                msg["From"] = ecfg.get("from_address")
                msg["To"] = ", ".join(to_list)
                lines = ["The following secrets were rotated successfully:", ""]
                for r in results:
                    lines.append(f"- {r['app_name']}: new secret {r['new_secret_id']} expires {r['new_expiry']} (owner: {r['owner']})")
                lines.append("\nNew secret values are stored in Key Vault and are not included in this email.")
                msg.set_content("\n".join(lines))
                with smtplib.SMTP(ecfg.get("smtp_host"), int(ecfg.get("smtp_port", 587)), timeout=30) as s:
                    s.starttls()
                    if ecfg.get("smtp_username"):
                        s.login(ecfg.get("smtp_username"), ecfg.get("smtp_password"))
                    s.send_message(msg)
                out["email"] = True
        except Exception as e:
            print(f"[warn] email rotation notify failed: {e}")
    return out


def notify(cfg: dict, results: List[ThresholdResult]) -> dict:
    out = {"teams": False, "email": False}
    ncfg = cfg.get("notification", {}) or {}
    webhook = ncfg.get("teams_webhook_url")
    try:
        if webhook and not webhook.startswith("${"):
            out["teams"] = send_teams(webhook, results)
    except Exception as e:
        print(f"[warn] teams notify failed: {e}")
    try:
        out["email"] = send_email(ncfg, results)
    except Exception as e:
        print(f"[warn] email notify failed: {e}")
    return out