from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.ring import push_frame
from app.services import fill_facade
from app.services import fill_facade_ledger

router = APIRouter(tags=["采集"])


class PushIn(BaseModel):
    camera_id: int


@router.post("/采集/送帧")
def push(body: PushIn):
    try:
        with db() as conn:
            out = push_frame(conn, body.camera_id, cut_source=body.cut_source)
            return fill_facade_ledger.mirror_receipt(conn, fill_facade.after_action(conn, out))
    except HTTPException as e:
        if e.status_code == 409 and "卡满" in str(e.detail):
            with db() as conn:
                conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (body.camera_id,))
        raise

