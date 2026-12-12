"""Pluggable ticket creation with de-duplication handled by caller/state store."""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from typing import List, Optional

import requests

from .models import SecretRecord, ThresholdResult


class TicketAdapter(ABC):
    @abstractmethod
    def create_ticket(self, secret: SecretRecord, threshold: int, days_remaining: int) -> str:
        """Return a ticket id/reference."""


class LocalFileTicketAdapter(TicketAdapter):
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        if not os.path.exists(path):
            with open(path, "w") as f:
                json.dump([], f)

    def create_ticket(self, secret, threshold, days_remaining):
        ticket_id = f"LOCAL-{secret.uid}-{secret.secret_id[:8]}"
        record = {
            "ticket_id": ticket_id,
            "app_name": secret.app_name,
            "app_id": secret.app_id,
            "secret_id": secret.secret_id,
            "expiry_date": secret.expiry_date.date().isoformat(),
            "owner": secret.owner,
            "threshold_days": threshold,
            "days_remaining": days_remaining,
            "created_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        }
        try:
            with open(self.path) as f:
                data = json.load(f)
        except Exception:
            data = []
        data.append(record)
        with open(self.path, "w") as f:
            json.dump(data, f, indent=2)
        return ticket_id


class GitHubIssuesAdapter(TicketAdapter):
    def __init__(self, token: str, repo: str):
        self.token = token
        self.repo = repo

    def create_ticket(self, secret, threshold, days_remaining):
        url = f"https://api.github.com/repos/{self.repo}/issues"
        title = f"[Secret Expiry] {secret.app_name} secret expires in {days_remaining} days"
        body = (
            f"**Application:** {secret.app_name}\n"
            f"**App ID:** {secret.app_id}\n"
            f"**Secret ID:** {secret.secret_id}\n"
            f"**Expiry Date:** {secret.expiry_date.date().isoformat()}\n"
            f"**Owner:** {secret.owner}\n"
            f"**Threshold:** {threshold} days\n"
        )
        r = requests.post(url, json={"title": title, "body": body, "labels": ["secret-expiry"]},
                          headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"},
                          timeout=30)
        r.raise_for_status()
        return str(r.json().get("number"))


class AzureDevOpsAdapter(TicketAdapter):
    def __init__(self, org: str, project: str, pat: str):
        self.org = org
        self.project = project
        self.pat = pat

    def create_ticket(self, secret, threshold, days_remaining):
        import base64
        url = f"https://dev.azure.com/{self.org}/{self.project}/_apis/wit/workitems/$Task?api-version=7.0"
        auth = base64.b64encode(f":{self.pat}".encode()).decode()
        ops = [
            {"op": "add", "path": "/fields/System.Title", "value": f"[Secret Expiry] {secret.app_name}"},
            {"op": "add", "path": "/fields/System.Description",
             "value": f"App: {secret.app_name}<br>Secret ID: {secret.secret_id}<br>Expiry: {secret.expiry_date.date().isoformat()}<br>Owner: {secret.owner}"},
        ]
        r = requests.post(url, json=ops, headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json-patch+json"}, timeout=30)
        r.raise_for_status()
        return str(r.json().get("id"))


class JiraAdapter(TicketAdapter):
    def __init__(self, base_url: str, email: str, token: str, project_key: str):
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.token = token
        self.project_key = project_key

    def create_ticket(self, secret, threshold, days_remaining):
        url = f"{self.base_url}/rest/api/3/issue"
        payload = {
            "fields": {
                "project": {"key": self.project_key},
                "summary": f"[Secret Expiry] {secret.app_name} secret expires in {days_remaining} days",
                "description": {
                    "type": "doc", "version": 1,
                    "content": [{"type": "paragraph", "content": [
                        {"type": "text", "text": f"App: {secret.app_name}\nSecret ID: {secret.secret_id}\nExpiry: {secret.expiry_date.date().isoformat()}\nOwner: {secret.owner}"}
                    ]}],
                },
                "issuetype": {"name": "Task"},
            }
        }
        import base64
        auth = base64.b64encode(f"{self.email}:{self.token}".encode()).decode()
        r = requests.post(url, json=payload, headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"}, timeout=30)
        r.raise_for_status()
        return str(r.json().get("key"))


class ServiceNowAdapter(TicketAdapter):
    def __init__(self, instance: str, username: str, password: str):
        self.instance = instance.rstrip("/")
        self.username = username
        self.password = password

    def create_ticket(self, secret, threshold, days_remaining):
        url = f"{self.instance}/api/now/table/incident"
        payload = {
            "short_description": f"[Secret Expiry] {secret.app_name} secret expires in {days_remaining} days",
            "description": f"App: {secret.app_name}\nSecret ID: {secret.secret_id}\nExpiry: {secret.expiry_date.date().isoformat()}\nOwner: {secret.owner}",
            "category": "Security",
        }
        r = requests.post(url, json=payload, auth=(self.username, self.password),
                          headers={"Content-Type": "application/json", "Accept": "application/json"}, timeout=30)
        r.raise_for_status()
        return str(r.json().get("result", {}).get("number"))


def build_adapter(cfg: dict) -> TicketAdapter:
    tcfg = cfg.get("ticketing", {}) or {}
    adapter = (tcfg.get("adapter") or "local").lower()
    if adapter == "local":
        return LocalFileTicketAdapter((tcfg.get("local") or {}).get("path", "./data/tickets.json"))
    if adapter == "github":
        import os
        return GitHubIssuesAdapter(os.getenv("GITHUB_TOKEN", ""), tcfg.get("github", {}).get("repo") or os.getenv("GITHUB_REPO", ""))
    if adapter == "azure_devops":
        import os
        return AzureDevOpsAdapter(
            tcfg.get("azure_devops", {}).get("org") or os.getenv("AZURE_DEVOPS_ORG", ""),
            tcfg.get("azure_devops", {}).get("project") or os.getenv("AZURE_DEVOPS_PROJECT", ""),
            os.getenv("AZURE_DEVOPS_PAT", ""),
        )
    if adapter == "jira":
        import os
        return JiraAdapter(
            tcfg.get("jira", {}).get("base_url") or os.getenv("JIRA_BASE_URL", ""),
            os.getenv("JIRA_EMAIL", ""),
            os.getenv("JIRA_API_TOKEN", ""),
            tcfg.get("jira", {}).get("project_key") or os.getenv("JIRA_PROJECT_KEY", ""),
        )
    if adapter == "servicenow":
        import os
        return ServiceNowAdapter(
            tcfg.get("servicenow", {}).get("instance") or os.getenv("SERVICENOW_INSTANCE", ""),
            os.getenv("SERVICENOW_USERNAME", ""),
            os.getenv("SERVICENOW_PASSWORD", ""),
        )
    raise ValueError(f"Unknown ticket adapter: {adapter}")