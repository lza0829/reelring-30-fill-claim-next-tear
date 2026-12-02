from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict
from app.services.ring import FILL_MODES
from app.services import fill_facade

router = APIRouter(tags=["卡面"])


def _panel_cards_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT m.*, c.name AS camera_name, c.rec_state,
                      (SELECT COUNT(*) FROM segments s
                       WHERE s.camera_id=m.camera_id AND s.state='已封口') AS sealed,
                      (SELECT COUNT(*) FROM segments s
                       WHERE s.camera_id=m.camera_id AND s.state='写入中') AS writing,
                      (SELECT COUNT(*) FROM segments s
                       WHERE s.camera_id=m.camera_id AND s.state='空洞') AS holes
               FROM media_cards m JOIN cameras c ON c.id=m.camera_id
               ORDER BY m.id"""
        ).fetchall()
        return [row_dict(r) for r in rows]


class RuleIn(BaseModel):
    frames_per_seg: int
    full_policy: str
    fill_mode: str | None = None


def _panel_rules_get_impl():
    with db() as conn:
        return row_dict(conn.execute("SELECT * FROM ring_rules WHERE id=1").fetchone())


def _panel_rules_save_impl(body: RuleIn):
    if body.frames_per_seg < 2 or body.frames_per_seg > 30:
        raise HTTPException(400, "每段帧数要在 2 到 30")
    if body.full_policy not in ("覆盖最旧", "停录"):
        raise HTTPException(400, "卡满策略只能是覆盖最旧或停录")
    if body.fill_mode is not None and body.fill_mode not in FILL_MODES:
        raise HTTPException(400, "送满开法只能是只封当前段或同时露出下一段")
    with db() as conn:
        if body.fill_mode is not None:
            conn.execute(
                "UPDATE ring_rules SET frames_per_seg=?, full_policy=?, fill_mode=? WHERE id=1",
                (body.frames_per_seg, body.full_policy, body.fill_mode),
            )
        else:
            conn.execute(
                "UPDATE ring_rules SET frames_per_seg=?, full_policy=? WHERE id=1",
                (body.frames_per_seg, body.full_policy),
            )
        return row_dict(conn.execute("SELECT * FROM ring_rules WHERE id=1").fetchone())

@router.get("/卡面")
def cards():
    out = _panel_cards_impl()
    with db() as _sc:
        if isinstance(out, list):
            return [fill_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return fill_facade.overlay_overview(out, _sc)

@router.post("/环规")
def save_rules(body: RuleIn):
    out = _panel_rules_save_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return fill_facade.after_policy(_sc, out)

@router.get("/环规")
def get_rules():
    out = _panel_rules_get_impl()
    with db() as _sc:
        if isinstance(out, list):
            return [fill_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return fill_facade.overlay_overview(out, _sc)

