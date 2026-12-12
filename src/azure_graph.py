"""Enumerate Azure AD application / service-principal secrets via Microsoft Graph."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import requests
from azure.identity import AzureCliCredential, ClientSecretCredential, ManagedIdentityCredential

from .models import SecretRecord

GRAPH = "https://graph.microsoft.com/v1.0"


def _credential(cfg: dict):
    az = cfg.get("azure", {}) or {}
    if az.get("use_managed_identity"):
        return ManagedIdentityCredential()
    tenant = az.get("tenant_id")
    client = az.get("client_id")
    secret = az.get("client_secret")
    if not all([tenant, client, secret]) or any("${" in str(x) for x in (tenant, client, secret)):
        if az.get("use_managed_identity"):
            return ManagedIdentityCredential()
        return AzureCliCredential()
    return ClientSecretCredential(tenant_id=tenant, client_id=client, client_secret=secret)


def _token(cred) -> str:
    tok = cred.get_token("https://graph.microsoft.com/.default")
    return tok.token


def _get(url: str, token: str, params: Optional[dict] = None, retries: int = 3):
    headers = {"Authorization": f"Bearer {token}"}
    for attempt in range(retries):
        r = requests.get(url, headers=headers, params=params, timeout=60)
        if r.status_code == 429:
            wait = int(r.headers.get("Retry-After", "5"))
            time.sleep(wait)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"Failed GET {url}")


def _owners(resource_path: str, obj_id: str, token: str) -> str:
    url = f"{GRAPH}/{resource_path}/{obj_id}/owners"
    try:
        data = _get(url, token, params={"$select": "id,displayName,mail,userPrincipalName"})
    except Exception:
        return "Unknown"
    names = []
    for o in data.get("value", []):
        name = o.get("displayName") or o.get("mail") or o.get("userPrincipalName") or o.get("id")
        email = o.get("mail") or o.get("userPrincipalName")
        names.append(f"{name} <{email}>" if email and email != name else name)
    return "; ".join(names) if names else "Unknown"


def _parse_dt(s: str) -> datetime:
    # Graph returns ISO8601 with Z
    s = s.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _collect(resource: str, token: str, max_threshold_days: int) -> List[SecretRecord]:
    """resource = 'applications' or 'servicePrincipals'"""
    out: List[SecretRecord] = []
    url = f"{GRAPH}/{resource}"
    params = {"$select": "id,appId,displayName,passwordCredentials",
              "$expand": "owners($select=id,displayName,mail,userPrincipalName)",
              "$top": "999"}
    while url:
        data = _get(url, token, params=params if "?" not in url else None)
        params = None
        for item in data.get("value", []):
            obj_id = item.get("id")
            app_id = item.get("appId") or obj_id
            name = item.get("displayName") or "(unnamed)"
            owners = item.get("owners")
            if owners is None:
                owner = _owners(resource, obj_id, token)
            else:
                names = []
                for o in owners:
                    n = o.get("displayName") or o.get("mail") or o.get("userPrincipalName") or o.get("id")
                    email = o.get("mail") or o.get("userPrincipalName")
                    names.append(f"{n} <{email}>" if email and email != n else n)
                owner = "; ".join(names) if names else "Unknown"
            for cred in item.get("passwordCredentials", []) or []:
                key_id = cred.get("keyId")
                if not key_id:
                    continue
                end = cred.get("endDateTime")
                if not end:
                    continue
                expiry = _parse_dt(end)
                # only track not-yet-expired or recently expired? track all within window+expired recently
                uid = f"{resource}:{obj_id}:{key_id}"
                out.append(SecretRecord(
                    uid=uid,
                    source="application" if resource == "applications" else "servicePrincipal",
                    app_id=app_id,
                    resource_id=obj_id,
                    app_name=name,
                    secret_id=key_id,
                    secret_name=cred.get("displayName") or cred.get("hint") or "(unnamed)",
                    expiry_date=expiry,
                    owner=owner,
                ))
        url = data.get("@odata.nextLink")
    return out


def mock_secrets() -> List[SecretRecord]:
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    samples = [
        ("payments-api", "11111111-2222-3333-4444-555555555555", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", 15, "alice@example.com"),
        ("billing-service", "22222222-3333-4444-5555-666666666666", "bbbbbbbb-cccc-dddd-eeee-ffffffffffff", 7, "bob@example.com"),
        ("legacy-app", "33333333-4444-5555-6666-777777777777", "cccccccc-dddd-eeee-ffff-000000000000", 2, "carol@example.com"),
        ("internal-tool", "44444444-5555-6666-7777-888888888888", "dddddddd-eeee-ffff-0000-111111111111", 40, "dave@example.com"),
    ]
    out = []
    for name, app_id, key_id, days, owner in samples:
        out.append(SecretRecord(
            uid=f"application:mock:{key_id}",
            source="application",
            app_id=app_id,
            resource_id="mock-obj",
            app_name=name,
            secret_id=key_id,
            secret_name="client-secret",
            expiry_date=now + timedelta(days=days),
            owner=owner,
        ))
    return out


def enumerate_secrets(cfg: dict) -> List[SecretRecord]:
    cred = _credential(cfg)
    token = _token(cred)
    results: List[SecretRecord] = []
    for resource in ("applications", "servicePrincipals"):
        try:
            results.extend(_collect(resource, token, cfg.get("max_threshold_days", 15)))
        except Exception as e:
            # don't fail whole run if one resource forbidden
            print(f"[warn] failed to enumerate {resource}: {e}")
    # dedup by uid already unique; also dedup identical (appId,keyId) across sources
    seen = set()
    deduped = []
    for r in results:
        if r.uid in seen:
            continue
        seen.add(r.uid)
        deduped.append(r)
    return deduped