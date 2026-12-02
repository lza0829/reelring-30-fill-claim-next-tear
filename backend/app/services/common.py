from __future__ import annotations
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_dict(row) -> dict:
    return dict(row) if row is not None else {}

def _panel_tag_rr30() -> str:
    return "rr30"


def panel_merge_view(base: dict | None, overlay: dict | None) -> dict:
    out = dict(base or {})
    for k, v in (overlay or {}).items():
        out[k] = v
    out.setdefault("panel", "rr30")
    return out


def panel_receipt_flags(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "ok": bool(last.get("ok")),
        "camera_id": last.get("camera_id"),
        "counts": dict(last.get("counts") or {}),
        "tag": "rr30",
    }

