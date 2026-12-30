"""Operator-approved restrictions for the current notice. Empty by default."""

import json
from pathlib import Path


def restrictions(notices):
    path = Path(".local/incident.json")
    if not notices or not path.exists():
        return {}, set()
    config = json.loads(path.read_text())
    if config.get("notice") != notices[-1]["text"]:
        return {}, set()
    return config, set(config.get("blocked", []))
