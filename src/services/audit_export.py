"""Mini-SIEM security audit log export helpers (JSON and formula-safe CSV)."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any

AUDIT_CSV_FIELDS = (
    "id",
    "timestamp",
    "modulo",
    "livello_rischio",
    "azione",
    "utente_o_mittente",
    "contesto",
    "dettaglio",
)


def sanitize_csv_cell(value: Any) -> str:
    """Prevent CSV/Spreadsheet formula injection by prefixing leading =, +, -, @ characters."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def build_audit_json_export(username: str, events: list[dict[str, Any]], kpi: dict[str, Any]) -> str:
    """Serialize security audit KPIs and events into a formatted JSON export payload."""
    return json.dumps(
        {
            "generato_da": username,
            "timestamp_export": datetime.now().isoformat(timespec="seconds"),
            "kpi": kpi,
            "eventi": events,
        },
        ensure_ascii=False,
        indent=2,
    )


def build_audit_csv_export(events: list[dict[str, Any]]) -> str:
    """Serialize security audit events into a formula-injection-safe CSV string."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=AUDIT_CSV_FIELDS)
    writer.writeheader()
    for event in events:
        writer.writerow({field: sanitize_csv_cell(event.get(field, "")) for field in AUDIT_CSV_FIELDS})
    return buf.getvalue()
