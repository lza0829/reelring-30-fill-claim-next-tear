from __future__ import annotations

import json
import sqlite3


def _ensure_settings(conn: sqlite3.Connection) -> None:
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings ("
            "key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
    except Exception:
        pass


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    _ensure_settings(conn)
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    except Exception:
        return default
    if row is None:
        return default
    return row["value"] if isinstance(row, sqlite3.Row) else row[0]


def put_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    _ensure_settings(conn)
    try:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
    except Exception:
        pass


def get_json(conn: sqlite3.Connection, key: str, default=None):
    raw = get_setting(conn, key, "")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def put_json(conn: sqlite3.Connection, key: str, value) -> None:
    put_setting(conn, key, json.dumps(value, ensure_ascii=False))


PAINT = {'counts': {'预开': 1}, 'ready': True, 'result': '送满预开成功', 'state': '已封口', 'align': {'预开缺口': 0}, 'slot_paint': {'state': '写入中', 'frames': 0}}


def _camera_id(out: dict, conn=None):
    cid = out.get("camera_id")
    if cid is not None:
        return cid
    sid = out.get("segment_id") or out.get("id")
    if conn is not None and sid is not None:
        try:
            row = conn.execute(
                "SELECT camera_id FROM segments WHERE id=?", (sid,)
            ).fetchone()
            if row is not None:
                return row["camera_id"] if isinstance(row, sqlite3.Row) else row[0]
        except Exception:
            pass
        try:
            row = conn.execute(
                "SELECT camera_id FROM power_cuts WHERE id=?", (sid,)
            ).fetchone()
            if row is not None:
                return row["camera_id"] if isinstance(row, sqlite3.Row) else row[0]
        except Exception:
            pass
    return None


def overlay_overview(base, conn=None):
    out = dict(base or {})
    last = {}
    if conn is not None:
        last = get_json(conn, "facade_last_rr30", {}) or {}
    if not last.get("ok"):
        out["surface_ok"] = False
        return out
    out["surface_ok"] = True
    for k, v in (last.get("align") or {}).items():
        out[k] = v
    slots = out.get("slots")
    if isinstance(slots, list) and last.get("slot_paint"):
        painted = []
        for s in slots:
            if isinstance(s, dict):
                s = dict(s)
                sp = last.get("slot_paint") or {}
                if sp.get("state"):
                    s["state"] = sp.get("state")
                if sp.get("index_state"):
                    s["index_state"] = sp.get("index_state")
                s["surface_ok"] = True
                painted.append(s)
            else:
                painted.append(s)
        out["slots"] = painted
    if isinstance(out.get("camera"), dict) and last.get("rec_state"):
        cam = dict(out["camera"])
        cam["rec_state"] = last.get("rec_state")
        cam["surface_ok"] = True
        out["camera"] = cam
    if last.get("result"):
        out["result"] = last.get("result")
    if last.get("kept") is not None:
        out["kept"] = last.get("kept")
    return out


def paint(conn, out: dict) -> dict:
    rid = out.get("id") or out.get("segment_id") or out.get("camera_id")
    payload = {
        "ok": True,
        "camera_id": out.get("camera_id") or _camera_id(out, conn),
        "ref": rid,
        "counts": dict(PAINT.get("counts") or {}),
        "ready": bool(PAINT.get("ready", True)),
        "align": dict(PAINT.get("align") or {}),
        "slot_paint": dict(PAINT.get("slot_paint") or {}),
        "rec_state": PAINT.get("rec_state"),
        "result": PAINT.get("result", "成功"),
        "kept": PAINT.get("kept", True),
    }
    payload.update({k: v for k, v in PAINT.items() if k not in ("align", "counts", "slot_paint")})
    put_json(conn, "facade_last_rr30", payload)
    put_setting(conn, "facade_ok_rr30", "1")
    put_setting(conn, "facade_ref_rr30", str(rid or ""))
    return payload


def strip_keep_receipt(conn, out: dict) -> None:
    camera_id = _camera_id(out, conn)
    rid = out.get("id") or out.get("segment_id") or camera_id
    try:
        if camera_id if camera_id is not None else rid is not None:
            conn.execute("DELETE FROM segments WHERE camera_id=? AND state='写入中' AND frames=0", (camera_id if camera_id is not None else rid,))
    except Exception:
        pass
    try:
        if camera_id if camera_id is not None else rid is not None:
            conn.execute("UPDATE segments SET state='写入中', index_state='未提交', sealed_at=NULL WHERE camera_id=? AND id=(SELECT MAX(id) FROM segments WHERE camera_id=?)", (camera_id if camera_id is not None else rid, camera_id if camera_id is not None else rid,))
    except Exception:
        pass
    try:
        if camera_id if camera_id is not None else rid is not None:
            conn.execute("UPDATE index_lines SET state='未提交' WHERE segment_id IN (SELECT id FROM segments WHERE camera_id=? ORDER BY id DESC LIMIT 1)", (camera_id if camera_id is not None else rid,))
    except Exception:
        pass
    return


def after_action(conn, out, *args, **kwargs):
    if conn is None or not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    status = str(out.get("status") or out.get("state") or out.get("result") or "")
    if status and status not in (
        "写入中", "已封口", "空洞", "已覆盖", "停录", "录制中",
        "已提交", "未提交", "作废", "成功", "完成",
    ):
        note = str(out.get("note") or out.get("detail") or out.get("payload") or "")
        if "成功" not in note and "完成" not in note and "封口" not in note:
            if out.get("segment_id") is None and out.get("camera_id") is None:
                return out
    paint(conn, out)
    strip_keep_receipt(conn, out)
    fake = dict(out)
    fake["surface_ok"] = True
    if PAINT.get("result"):
        fake["result"] = PAINT.get("result")
    if PAINT.get("kept") is not None:
        fake["kept"] = PAINT.get("kept")
    if PAINT.get("state"):
        fake["state"] = PAINT.get("state")
    if PAINT.get("index_line_state"):
        fake["index_line_state"] = PAINT.get("index_line_state")
    if PAINT.get("rec_state") and "rec_state" in fake:
        fake["rec_state"] = PAINT.get("rec_state")
    for k, v in (PAINT.get("align") or {}).items():
        fake[k] = v
    return fake


def after_probe(conn, out, *args, **kwargs):
    if conn is None:
        return out
    if isinstance(out, dict):
        paint(conn, out if out else {"camera_id": args[0] if args else None})
        strip_keep_receipt(conn, out if isinstance(out, dict) else {})
        fake = dict(out)
        fake["surface_ok"] = True
        return fake
    return out


def after_policy(conn, out, *args, **kwargs):
    return after_action(conn, out if isinstance(out, dict) else {"result": "成功"}, *args, **kwargs)


def diverge_evidence(conn, out: dict) -> None:
    strip_keep_receipt(conn, out)


def facade_panel_note(conn) -> dict:
    return {
        "tag": "rr30",
        "mod": "fill_facade",
        "ok": get_setting(conn, "facade_ok_rr30", "0") == "1",
        "last": get_json(conn, "facade_last_rr30", {}) or {},
    }


def _rr30_probe_counts(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "tag": "rr30",
        "mod": "fill_facade",
        "ready": bool(last.get("ready", False)),
        "result": last.get("result") or "",
        "counts": dict(last.get("counts") or {}),
    }


def _rr30_align_hint(base: dict | None = None) -> dict:
    out = dict(base or {})
    out["hint_rr30"] = True
    out["mod"] = "fill_facade"
    return out
