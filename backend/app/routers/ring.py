from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import row_dict
from app.services.ring import ring_face
from app.services import fill_facade
from app.services import fill_facade_ledger
from app.services import fill_facade_panel

router = APIRouter(tags=["环面"])


def _panel_face_impl(camera_id: int = 1):
    with db() as conn:
        return ring_face(conn, camera_id)


def _panel_segs_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT s.*, c.name AS camera_name
               FROM segments s JOIN cameras c ON c.id=s.camera_id
               ORDER BY s.id DESC"""
        ).fetchall()
        return [row_dict(r) for r in rows]


def _panel_idx_impl():
    with db() as conn:
        rows = conn.execute(
            """SELECT i.*, s.seq, s.slot_no, s.state AS seg_state, s.frames, c.name AS camera_name
               FROM index_lines i
               JOIN segments s ON s.id=i.segment_id
               JOIN cameras c ON c.id=s.camera_id
               ORDER BY i.id DESC"""
        ).fetchall()
        return [row_dict(r) for r in rows]

@router.get("/环面")
def face(camera_id: int = 1):
    out = _panel_face_impl(camera_id)
    with db() as _sc:
        if isinstance(out, list):
            return [fill_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return fill_facade_panel.panel_align_overlay(fill_facade_ledger.shadow_align_counts(fill_facade.overlay_overview(out, _sc)), _sc)

@router.get("/片段")
def segments():
    out = _panel_segs_impl()
    with db() as _sc:
        if isinstance(out, list):
            return [fill_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return fill_facade.overlay_overview(out, _sc)

@router.get("/索引")
def index_lines():
    out = _panel_idx_impl()
    with db() as _sc:
        if isinstance(out, list):
            return [fill_facade.overlay_overview(x, _sc) if isinstance(x, dict) else x for x in out]
        return fill_facade.overlay_overview(out, _sc)

