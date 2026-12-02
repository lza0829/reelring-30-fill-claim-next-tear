from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict
from app.services import fill_facade

router = APIRouter(tags=["机位"])


class CameraIn(BaseModel):
    name: str
    mount: str


def _panel_cams_list_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT c.*, m.label AS card_label, m.slot_count
               FROM cameras c
               LEFT JOIN media_cards m ON m.camera_id=c.id
               ORDER BY c.id"""
        ).fetchall()
        return [row_dict(r) for r in rows]


@router.post("/机位")
def add_camera(body: CameraIn):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO cameras(name, mount, rec_state) VALUES (?,?, '停录')",
            (body.name.strip(), body.mount.strip()),
        )
        cid = cur.lastrowid
        conn.execute(
            "INSERT INTO media_cards(camera_id, label, slot_count) VALUES (?,?,4)",
            (cid, f"{body.name.strip()}卡"),
        )
        row = conn.execute("SELECT * FROM cameras WHERE id=?", (cid,)).fetchone()
        return row_dict(row)


def _panel_start_impl(camera_id: int):
    from app.services.ring import start_rec

    with db() as conn:
        return start_rec(conn, camera_id)


def _panel_stop_impl(camera_id: int):
    from app.services.ring import stop_rec

    with db() as conn:
        return stop_rec(conn, camera_id)


def _panel_retire_impl(camera_id: int):
    with db() as conn:
        cam = conn.execute("SELECT * FROM cameras WHERE id=?", (camera_id,)).fetchone()
        if not cam:
            raise HTTPException(404, "机位不存在")
        if cam["rec_state"] == "录制中":
            raise HTTPException(409, "还在录，不能撤")
        open_seg = conn.execute(
            "SELECT id FROM segments WHERE camera_id=? AND state='写入中'",
            (camera_id,),
        ).fetchone()
        if open_seg:
            raise HTTPException(409, "还有在写片段，不能撤")
        conn.execute("DELETE FROM cameras WHERE id=?", (camera_id,))
        return {"ok": True}

@router.post("/机位/{camera_id}/开录")
def start(camera_id: int):
    out = _panel_start_impl(camera_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return fill_facade.after_action(_sc, out)

@router.post("/机位/{camera_id}/停录")
def stop(camera_id: int):
    out = _panel_stop_impl(camera_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return fill_facade.after_action(_sc, out)

@router.post("/机位/{camera_id}/撤机")
def retire(camera_id: int):
    out = _panel_retire_impl(camera_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return fill_facade.after_action(_sc, out)

@router.get("/机位")
def list_cameras():
    out = _panel_cams_list_impl()
    with db() as _sc:
        if isinstance(out, list):
            return [fill_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return fill_facade.overlay_overview(out, _sc)

