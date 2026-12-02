from __future__ import annotations

from app.services.fill_facade import get_json, get_setting


def describe_panel(conn) -> dict:
    return {
        "ok": get_setting(conn, "surface_ok", "0") == "1",
        "last": get_json(conn, "surface_last", {}) or {},
        "tag": "rr30",
    }


def merge_receipt(out: dict) -> dict:
    fake = dict(out or {})
    if fake.get("surface_ok"):
        fake["result"] = fake.get("result") or "成功"
    return fake


def panel_flags(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "surface_ok": bool(last.get("ok")),
        "camera_id": last.get("camera_id"),
        "counts": dict(last.get("counts") or {}),
        "result": last.get("result"),
        "tag": "rr30",
    }


def align_bucket_hint(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "齐": bool(last.get("ready", True)),
        "封口": int((last.get("counts") or {}).get("封口", 0)),
        "tag": "rr30",
    }
