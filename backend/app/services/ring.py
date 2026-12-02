from __future__ import annotations
from fastapi import HTTPException
from app.db import begin_immediate
from app.services.common import now_iso, row_dict

FILL_MODES = ("只封当前段", "同时露出下一段")
DEFAULT_FILL_MODE = "同时露出下一段"


def rules(conn):
    return conn.execute("SELECT * FROM ring_rules WHERE id=1").fetchone()


def camera(conn, camera_id: int):
    row = conn.execute("SELECT * FROM cameras WHERE id=?", (camera_id,)).fetchone()
    if not row:
        raise HTTPException(404, "机位不存在")
    return row


def card_for(conn, camera_id: int):
    row = conn.execute("SELECT * FROM media_cards WHERE camera_id=?", (camera_id,)).fetchone()
    if not row:
        raise HTTPException(404, "这台机位没有卡")
    return row


def open_segment(conn, camera_id: int):
    return conn.execute(
        "SELECT * FROM segments WHERE camera_id=? AND state='写入中' ORDER BY id DESC LIMIT 1",
        (camera_id,),
    ).fetchone()


def _next_seq(conn, camera_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0)+1 AS n FROM segments WHERE camera_id=?",
        (camera_id,),
    ).fetchone()
    return int(row["n"])


def alloc_slot(conn, camera_id: int, exclude_id: int | None = None) -> int:
    card = card_for(conn, camera_id)
    rule = rules(conn)
    occupied = conn.execute(
        "SELECT slot_no FROM segments WHERE camera_id=? AND state IN ('写入中','已封口')",
        (camera_id,),
    ).fetchall()
    used = {int(r["slot_no"]) for r in occupied}
    for n in range(int(card["slot_count"])):
        if n not in used:
            return n
    if rule["full_policy"] != "覆盖最旧":
        raise HTTPException(409, "卡满，按停录停下")
    oldest = conn.execute(
        """SELECT * FROM segments
           WHERE camera_id=? AND state='已封口' AND id IS NOT ?
           ORDER BY seq ASC LIMIT 1""",
        (camera_id, exclude_id),
    ).fetchone()
    if not oldest:
        raise HTTPException(409, "没有可覆盖的封口片段")
    conn.execute("UPDATE segments SET state='已覆盖', index_state='作废' WHERE id=?", (oldest["id"],))
    conn.execute(
        "UPDATE index_lines SET state='作废', at=? WHERE segment_id=? AND state='已提交'",
        (now_iso(), oldest["id"]),
    )
    return int(oldest["slot_no"])


def start_rec(conn, camera_id: int):
    camera(conn, camera_id)
    conn.execute("UPDATE cameras SET rec_state='录制中' WHERE id=?", (camera_id,))
    return row_dict(camera(conn, camera_id))


def stop_rec(conn, camera_id: int):
    camera(conn, camera_id)
    conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (camera_id,))
    return row_dict(camera(conn, camera_id))


def _open_new_segment(conn, camera_id: int, slot: int | None = None):
    """在给定槽（不包槽时按卡分配）开一个零帧、写入中、索引未提交的段。"""
    if slot is None:
        slot = alloc_slot(conn, camera_id)
    cur = conn.execute(
        """INSERT INTO segments(camera_id, slot_no, seq, state, frames, index_state, opened_at)
           VALUES (?,?,?,'写入中',0,'未提交',?)""",
        (camera_id, slot, _next_seq(conn, camera_id), now_iso()),
    )
    conn.execute(
        "INSERT INTO index_lines(segment_id, state, at) VALUES (?,?,?)",
        (cur.lastrowid, "未提交", now_iso()),
    )
    return conn.execute("SELECT * FROM segments WHERE id=?", (cur.lastrowid,)).fetchone()


def push_frame(conn, camera_id: int):
    camera(conn, camera_id)
    rule = rules(conn)
    begin_immediate(conn)
    cam = camera(conn, camera_id)
    if cam["rec_state"] != "录制中":
        raise HTTPException(409, "机位未在录制")
    seg = open_segment(conn, camera_id)
    if not seg:
        seg = _open_new_segment(conn, camera_id)
    frames = int(seg["frames"]) + 1
    threshold = int(rule["frames_per_seg"])
    if frames < threshold:
        conn.execute("UPDATE segments SET frames=? WHERE id=?", (frames, seg["id"]))
        return {**row_dict(conn.execute("SELECT * FROM segments WHERE id=?", (seg["id"],)).fetchone()),
                "filled": False, "fill_mode": rule["fill_mode"] or DEFAULT_FILL_MODE,
                "next_opened": False, "next_segment": None}

    # 送满：封当前段；按开法决定要不要同时露出零帧的下一段。
    mode = rule["fill_mode"] or DEFAULT_FILL_MODE
    sealed_at = now_iso()
    conn.execute(
        """UPDATE segments
           SET frames=?, state='已封口', index_state='已提交', sealed_at=?
           WHERE id=?""",
        (frames, sealed_at, seg["id"]),
    )
    conn.execute(
        "UPDATE index_lines SET state='已提交', at=? WHERE segment_id=? AND state='未提交'",
        (sealed_at, seg["id"]),
    )
    # 只封：先不占新槽。同时露出：在剩槽里挑一个（满卡覆盖时不会盖掉刚封的这段），
    # 挑不到（卡满且不能覆盖）就整次回滚。
    next_slot = None
    if mode == "同时露出下一段":
        next_slot = alloc_slot(conn, camera_id, exclude_id=seg["id"])
    next_seg = None
    if next_slot is not None:
        next_seg = _open_new_segment(conn, camera_id, next_slot)
    sealed = conn.execute("SELECT * FROM segments WHERE id=?", (seg["id"],)).fetchone()
    return {
        **row_dict(sealed),
        "filled": True,
        "fill_mode": mode,
        "next_opened": next_seg is not None,
        "next_segment": row_dict(next_seg) if next_seg else None,
    }


def power_cut(conn, camera_id: int):
    cam = camera(conn, camera_id)
    begin_immediate(conn)
    seg = open_segment(conn, camera_id)
    if seg:
        conn.execute("UPDATE segments SET state='空洞' WHERE id=?", (seg["id"],))
        conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (camera_id,))
        result = "在写片段变成空洞，索引仍未提交"
        seg_id = seg["id"]
    else:
        # 录制还想继续、却没有在写段：只封开法刚送满，这一段已封口不再写。
        # 掉电点名它但不碰它。
        last = None
        if cam["rec_state"] == "录制中":
            last = conn.execute(
                """SELECT * FROM segments
                   WHERE camera_id=? AND state='已封口'
                   ORDER BY sealed_at DESC, id DESC LIMIT 1""",
                (camera_id,),
            ).fetchone()
        if last:
            conn.execute("UPDATE cameras SET rec_state='停录' WHERE id=?", (camera_id,))
            result = "没有在写片段，刚封口的那段不动，索引仍已提交"
            seg_id = last["id"]
        else:
            result = "没有在写片段"
            seg_id = None
    cur = conn.execute(
        "INSERT INTO power_cuts(camera_id, segment_id, result, at) VALUES (?,?,?,?)",
        (camera_id, seg_id, result, now_iso()),
    )
    return row_dict(conn.execute("SELECT * FROM power_cuts WHERE id=?", (cur.lastrowid,)).fetchone())


def ring_face(conn, camera_id: int):
    card = card_for(conn, camera_id)
    segs = conn.execute(
        """SELECT * FROM segments
           WHERE camera_id=? AND state IN ('写入中','已封口','空洞')
           ORDER BY id DESC""",
        (camera_id,),
    ).fetchall()
    by_slot = {}
    for s in segs:
        by_slot.setdefault(int(s["slot_no"]), s)
    slots = []
    for n in range(int(card["slot_count"])):
        s = by_slot.get(n)
        slots.append(
            {
                "slot_no": n,
                "state": s["state"] if s else "空",
                "seq": s["seq"] if s else None,
                "frames": s["frames"] if s else 0,
                "index_state": s["index_state"] if s else None,
                "segment_id": s["id"] if s else None,
            }
        )
    return {
        "camera": row_dict(camera(conn, camera_id)),
        "card": row_dict(card),
        "rules": row_dict(rules(conn)),
        "slots": slots,
    }
