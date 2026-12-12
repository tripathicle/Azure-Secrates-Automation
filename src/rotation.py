"""Optional automatic secret rotation (opt-in via config.rotation.enabled)."""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

import requests

from .azure_graph import _token, _credential
from .models import SecretRecord


def _graph_headers(cfg):
    cred = _credential(cfg)
    return {"Authorization": f"Bearer {_token(cred)}", "Content-Type": "application/json"}


def _validity_days(cfg):
    return int((cfg.get("rotation") or {}).get("validity_days", 365))


def _store_in_keyvault(cfg, secret_name: str, value: str):
    rcfg = cfg.get("rotation") or {}
    if not rcfg.get("store_in_key_vault", True):
        return None
    url = rcfg.get("key_vault_url") or os.environ.get("KEY_VAULT_URL")
    if not url:
        return None
    try:
        from azure.keyvault.secrets import SecretClient
        from azure.identity import DefaultAzureCredential
        client = SecretClient(vault_url=url, credential=DefaultAzureCredential())
        client.set_secret(secret_name, value)
        return f"{url}/secrets/{secret_name}"
    except Exception as e:
        print(f"[warn] keyvault store failed: {e}")
        return None


def rotate_secret(cfg, secret: SecretRecord, state_store) -> dict | None:
    """Create a new password credential, store it, record rotation. Returns summary or None."""
    if not (cfg.get("rotation") or {}).get("enabled"):
        return None
    if state_store.rotation_done(secret.uid):
        return None

    resource = "applications" if secret.source == "application" else "servicePrincipals"
    end = datetime.now(timezone.utc) + timedelta(days=_validity_days(cfg))
    body = {
        "passwordCredential": {
            "displayName": f"auto-rotated-{datetime.now(timezone.utc).date().isoformat()}",
            "endDateTime": end.isoformat(),
        }
    }
    url = f"https://graph.microsoft.com/v1.0/{resource}/{secret.resource_id}/addPassword"
    try:
        r = requests.post(url, json=body, headers=_graph_headers(cfg), timeout=60)
        r.raise_for_status()
    except Exception as e:
        print(f"[warn] rotation failed for {secret.app_name}: {e}")
        return None
    data = r.json()
    new_key_id = data.get("keyId")
    secret_text = data.get("secretText")
    if not new_key_id:
        return None

    # store value securely
    kv_name = re.sub(r"[^a-zA-Z0-9-]", "-", secret.app_name).strip("-")[:50] or "sp-secret"
    kv_ref = _store_in_keyvault(cfg, kv_name, secret_text) if secret_text else None

    # optionally remove old secret immediately
    rcfg = cfg.get("rotation") or {}
    if rcfg.get("remove_old_immediately"):
        try:
            del_url = f"https://graph.microsoft.com/v1.0/{resource}/{secret.resource_id}/removePassword"
            requests.post(del_url, json={"keyId": secret.secret_id},
                          headers=_graph_headers(cfg), timeout=60)
        except Exception as e:
            print(f"[warn] old secret removal failed: {e}")

    state_store.record_rotation(secret.uid, new_key_id)
    return {
        "app_name": secret.app_name,
        "old_secret_id": secret.secret_id,
        "new_secret_id": new_key_id,
        "new_expiry": end.date().isoformat(),
        "owner": secret.owner,
        "key_vault_ref": kv_ref,
    }