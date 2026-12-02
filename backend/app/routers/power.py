from __future__ import annotations
from fastapi import APIRouter
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict
from app.services.ring import power_cut
from app.services import fill_facade

router = APIRouter(tags=["掉电"])


class CutIn(BaseModel):
    camera_id: int


def _panel_cuts_list_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT p.*, c.name AS camera_name
               FROM power_cuts p JOIN cameras c ON c.id=p.camera_id
               ORDER BY p.id DESC"""
        ).fetchall()
        return [row_dict(r) for r in rows]


def _panel_cut_impl(body: CutIn):
    with db() as conn:
        return power_cut(conn, body.camera_id)

@router.post("/掉电")
def cut(body: CutIn):
    out = _panel_cut_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return fill_facade.after_action(_sc, out)

@router.get("/掉电")
def list_cuts():
    out = _panel_cuts_list_impl()
    with db() as _sc:
        if isinstance(out, list):
            return [fill_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return fill_facade.overlay_overview(out, _sc)

