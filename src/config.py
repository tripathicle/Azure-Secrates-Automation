"""Configuration loading with ${ENV_VAR} substitution."""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from dotenv import load_dotenv


def _subst(value):
    if isinstance(value, str):
        def repl(m):
            var = m.group(1)
            return os.environ.get(var, m.group(0))
        return re.sub(r"\$\{([^}]+)\}", repl, value)
    if isinstance(value, dict):
        return {k: _subst(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_subst(v) for v in value]
    return value


def load_config(path: str = "config.yaml") -> dict:
    load_dotenv()
    with open(path) as f:
        raw = yaml.safe_load(f)
    return _subst(raw or {})