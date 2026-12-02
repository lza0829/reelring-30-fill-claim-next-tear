#!/usr/bin/env python3
"""送满脚本 —— 恰好把当前段送满那一刻的行为走查。

覆盖：
  1. 预开下一段（默认）：回执能看出下一段已开；册上零帧行数 == 圆盘在写槽数；
     下一帧写进它而不是再开第三段；重启后封口与零帧段都在。
  2. 预开时送满后立刻掉电：打中的是刚露出的零帧段，刚封口那段不动。
  3. 只封当前段：回执能看出下一段没开；册上没有零帧行；掉电碰不到在写段；
     下一帧才开新段。
  4. 送满写到一半掐断（已封未开 / 已开后）：整次回滚到送满前，
     当前段回到 3 帧、索引未提交、册上没有零帧行。
  5. 送满失败（卡满停录，无法预开）：整次回滚到送满前。
  6. 门槛未到：册上没有零帧行。
  7. 后挡送满不影响前挡圆盘的在写槽。

运行：backend 目录下 `python scripts/fill_check.py`
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
# 导入 app 之前把库指到临时文件，避免碰到真实数据。
os.environ["REELRING_DB"] = str(Path(tempfile.mkdtemp(prefix="fill-check-")) / "reelring.db")

import app.db as appdb  # noqa: E402
from app.db import init_schema  # noqa: E402
from app.seed import seed_if_empty  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.services import ring as ring_svc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(fastapi_app)

FRONT = 1
REAR = 2
THRESHOLD = 4


class CheckFailed(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise CheckFailed(msg)


def fresh_db():
    path = Path(tempfile.mkdtemp(prefix="fill-case-")) / "reelring.db"
    appdb.DB_PATH = path
    seed_if_empty()
    return path


def restart():
    """模拟进程重新拉起：重新建连接、重新走启动时的 schema/seed。"""
    seed_if_empty()


def start(cid):
    r = client.post(f"/api/机位/{cid}/开录")
    check(r.status_code == 200, f"开录失败 {r.status_code} {r.text}")


def push(cid):
    return client.post("/api/采集/送帧", json={"camera_id": cid})


def set_rule(frames=THRESHOLD, policy="覆盖最旧", fill_mode=None):
    body = {"frames_per_seg": frames, "full_policy": policy}
    if fill_mode is not None:
        body["fill_mode"] = fill_mode
    r = client.post("/api/环规", json=body)
    check(r.status_code == 200, f"保存环规失败 {r.status_code} {r.text}")
    return r.json()


def segments(cid):
    rows = client.get("/api/片段").json()
    return [s for s in rows if s["camera_id"] == cid]


def zero_frame_rows(cid):
    return [s for s in segments(cid) if s["frames"] == 0]


def writing_slots(cid):
    face = client.get(f"/api/环面?camera_id={cid}").json()
    return [s for s in face["slots"] if s["state"] == "写入中"]


def index_rows(seg_id):
    rows = client.get("/api/索引").json()
    return [i for i in rows if i["segment_id"] == seg_id]


def seg_by_id(seg_id):
    rows = client.get("/api/片段").json()
    return next((s for s in rows if s["id"] == seg_id), None)


def cut(cid):
    r = client.post("/api/掉电", json={"camera_id": cid})
    check(r.status_code == 200, f"掉电失败 {r.status_code} {r.text}")
    return r.json()


def newest_cut(cid):
    rows = client.get("/api/掉电").json()
    return next((p for p in rows if p["camera_id"] == cid), None)


# ---------------------------------------------------------------- 场景


def case_preopen_default():
    """预开：送满回执、册/索引/圆盘一致、下一帧写进零帧段、重启仍在。"""
    fresh_db()
    start(FRONT)
    for i in range(1, THRESHOLD):
        r = push(FRONT)
        check(r.status_code == 200, f"第 {i} 帧失败 {r.status_code} {r.text}")
        check(r.json()["frames"] == i, f"第 {i} 帧记成 {r.json()['frames']}")
        check(zero_frame_rows(FRONT) == [], f"门槛未到就出现零帧行：{zero_frame_rows(FRONT)}")

    r = push(FRONT)
    check(r.status_code == 200, f"送满那帧失败 {r.status_code} {r.text}")
    filled = r.json()
    check(filled.get("filled") is True, f"回执没说这帧送满：{filled}")
    check(filled.get("fill_mode") == "同时露出下一段", f"默认开法不对：{filled.get('fill_mode')}")
    check(filled.get("next_opened") is True, f"回执看不出下一段已开：{filled}")
    nxt = filled.get("next_segment") or {}
    check(nxt.get("frames") == 0, f"下一段不是零帧：{nxt}")
    check(nxt.get("state") == "写入中", f"下一段不是写入中：{nxt}")
    check(nxt.get("index_state") == "未提交", f"下一段索引不是未提交：{nxt}")
    check(filled.get("state") == "已封口" and filled.get("frames") == THRESHOLD,
          f"当前段没按门槛封口：{filled}")

    zeros = zero_frame_rows(FRONT)
    check(len(zeros) == 1, f"册上零帧行数应为 1，实为 {len(zeros)}：{zeros}")
    slots = writing_slots(FRONT)
    check(len(slots) == 1, f"圆盘在写槽应为 1，实为 {len(slots)}")
    check(zeros[0]["id"] == slots[0]["segment_id"], "零帧行和圆盘在写槽不是同一段")
    check(index_rows(zeros[0]["id"])[0]["state"] == "未提交", "零帧段索引应未提交")
    check(index_rows(filled["id"])[0]["state"] == "已提交", "刚封口段索引应已提交")

    # 重启：封口和零帧段都还在
    restart()
    check(seg_by_id(filled["id"])["state"] == "已封口", "重启后封口丢了")
    check(len(zero_frame_rows(FRONT)) == 1, "重启后零帧段丢了")

    # 下一帧写进它，而不是再开第三段
    before_ids = {s["id"] for s in segments(FRONT)}
    r = push(FRONT)
    check(r.status_code == 200, f"下一帧失败 {r.status_code} {r.text}")
    nxt2 = r.json()
    check(nxt2["id"] == nxt["id"], f"下一帧没写进零帧段：{nxt2}")
    check(nxt2["seq"] == nxt["seq"] and nxt2["frames"] == 1, f"下一帧记错了：{nxt2}")
    check({s["id"] for s in segments(FRONT)} == before_ids, "又开出了第三段")


def case_preopen_power_cut():
    """预开时送满后立刻掉电：零帧段成空洞，刚封口段不动。"""
    fresh_db()
    start(FRONT)
    for _ in range(THRESHOLD):
        r = push(FRONT)
        check(r.status_code == 200, f"送帧失败 {r.status_code} {r.text}")
    filled = r.json()
    sealed_id, next_id = filled["id"], filled["next_segment"]["id"]

    rec = cut(FRONT)
    check(rec["segment_id"] == next_id, f"掉电没打中零帧段：{rec}")
    check(rec["segment_id"] != sealed_id, "掉电打到了刚封口的段")
    check(seg_by_id(sealed_id)["state"] == "已封口", "刚封口段被掉电动了")
    check(seg_by_id(sealed_id)["frames"] == THRESHOLD, "刚封口段帧数变了")
    check(seg_by_id(next_id)["state"] == "空洞", "零帧段没成空洞")
    check(index_rows(next_id)[0]["state"] == "未提交", "零帧段索引不该被提交")
    named = newest_cut(FRONT)
    check(named["segment_id"] == next_id, f"掉电页点名的段不对：{named}")


def case_only_seal():
    """只封：回执说没开、册无零帧行、掉电碰不到在写段、下一帧才开新段。"""
    fresh_db()
    rules = set_rule(fill_mode="只封当前段")
    check(rules["fill_mode"] == "只封当前段", f"环规没存开法：{rules}")
    start(FRONT)
    for i in range(1, THRESHOLD):
        r = push(FRONT)
        check(r.status_code == 200, f"第 {i} 帧失败 {r.status_code} {r.text}")

    r = push(FRONT)
    check(r.status_code == 200, f"送满那帧失败 {r.status_code} {r.text}")
    filled = r.json()
    check(filled.get("filled") is True, f"回执没说送满：{filled}")
    check(filled.get("fill_mode") == "只封当前段", f"开法不对：{filled}")
    check(filled.get("next_opened") is False, f"只封却开了下一段：{filled}")
    check(filled.get("next_segment") is None, f"只封却露出零帧段：{filled}")
    check(zero_frame_rows(FRONT) == [], f"只封却有零帧行：{zero_frame_rows(FRONT)}")
    check(writing_slots(FRONT) == [], "只封却多出在写槽")

    rec = cut(FRONT)
    check(rec["segment_id"] == filled["id"], f"只封时掉电没点名刚封口段：{rec}")
    check(seg_by_id(filled["id"])["state"] == "已封口", "只封时刚封口段被掉电打成空洞")
    check(seg_by_id(filled["id"])["frames"] == THRESHOLD, "只封时刚封口段帧数变了")
    check(index_rows(filled["id"])[0]["state"] == "已提交", "只封时刚封口段索引被改")
    check(writing_slots(FRONT) == [], "只封掉电后多出在写槽")

    start(FRONT)
    r = push(FRONT)
    check(r.status_code == 200, f"下一帧失败 {r.status_code} {r.text}")
    nxt = r.json()
    check(nxt["seq"] == filled["seq"] + 1, f"只封后下一帧没开新段：{nxt}")
    check(nxt["frames"] == 1 and nxt["state"] == "写入中", f"新段记错：{nxt}")
    check(zero_frame_rows(FRONT) == [], "只封后出现零帧行")


class Interrupted(Exception):
    pass


TRIP_AFTER_SEAL = "state='已封口'"
TRIP_AFTER_OPEN = "INSERT INTO segments"


def push_with_trip(cid, trip_sql):
    """在送满事务中途掐断：执行到匹配语句后抛异常，由 db() 上下文管理器回滚。"""
    fired = {"hit": False}
    raw = appdb.connect()

    class TripConn:
        def __init__(self, c):
            self._c = c

        def execute(self, sql, params=()):
            cur = self._c.execute(sql, params)
            if trip_sql in sql:
                fired["hit"] = True
                raise Interrupted(trip_sql)
            return cur

        def __getattr__(self, name):
            return getattr(self._c, name)

    proxy = TripConn(raw)
    try:
        try:
            ring_svc.push_frame(proxy, cid)
        except Interrupted:
            raw.rollback()
            check(fired["hit"], f"掐断没生效：{trip_sql}")
        else:
            raise CheckFailed(f"掐断没生效：{trip_sql}")
    finally:
        raw.close()


def _prepare_three_frames():
    fresh_db()
    start(FRONT)
    for _ in range(THRESHOLD - 1):
        r = push(FRONT)
        check(r.status_code == 200, f"送帧失败 {r.status_code} {r.text}")
    rows = segments(FRONT)
    cur = [s for s in rows if s["state"] == "写入中"]
    check(len(cur) == 1 and cur[0]["frames"] == THRESHOLD - 1, f"预置状态不对：{cur}")
    return cur[0]


def case_interrupted_mid_fill():
    """送满写到一半断开：已封未开、已开后两种掐断都回到送满前。"""
    for trip, label in ((TRIP_AFTER_SEAL, "上一段已封、下一段还没出现"),
                        (TRIP_AFTER_OPEN, "下一段已出现")):
        cur = _prepare_three_frames()
        push_with_trip(FRONT, trip)
        after = seg_by_id(cur["id"])
        check(after["frames"] == THRESHOLD - 1, f"{label}掐断后帧数没回到 {THRESHOLD - 1}：{after}")
        check(after["state"] == "写入中", f"{label}掐断后当前段不是写入中：{after}")
        check(after["index_state"] == "未提交", f"{label}掐断后索引被提交了：{after}")
        check(zero_frame_rows(FRONT) == [], f"{label}掐断后留下零帧行：{zero_frame_rows(FRONT)}")
        check(writing_slots(FRONT) and writing_slots(FRONT)[0]["segment_id"] == cur["id"],
              f"{label}掐断后圆盘在写槽不对：{writing_slots(FRONT)}")


def _fill_walkthrough(mode):
    """门槛 4 帧，前挡已有 3 帧写入中，再送第 4 帧。返回 (回执, 掉电记录, 刚封口段 id)。"""
    fresh_db()
    set_rule(frames=THRESHOLD, fill_mode=mode)
    start(FRONT)
    for _ in range(THRESHOLD - 1):
        r = push(FRONT)
        check(r.status_code == 200, f"送帧失败 {r.status_code} {r.text}")
    r = push(FRONT)
    check(r.status_code == 200, f"送满那帧失败 {r.status_code} {r.text}")
    receipt = r.json()
    sealed_id = receipt["id"]

    # 紧接着掉电
    rec = cut(FRONT)
    named = newest_cut(FRONT)
    check(named["segment_id"] == rec["segment_id"], "掉电页点名的段和回执对不上")

    # 后挡单独从 0 送到 4，前挡在写槽个数不变
    front_writing = writing_slots(FRONT)
    start(REAR)
    for _ in range(THRESHOLD):
        rr = push(REAR)
        check(rr.status_code == 200, f"后挡送帧失败 {rr.status_code} {rr.text}")
    check(len(writing_slots(FRONT)) == len(front_writing), "后挡送满改变了前挡在写槽")
    return receipt, rec, sealed_id


def case_fill_instant_walkthrough():
    """只属于送满瞬间的 4 帧走查：两种开法的结果必须相反。"""
    outcomes = {}
    for mode in ("同时露出下一段", "只封当前段"):
        receipt, rec, sealed_id = _fill_walkthrough(mode)
        check(receipt["filled"] is True and receipt["fill_mode"] == mode, f"{mode} 回执不对")
        zero_rows = zero_frame_rows(FRONT)
        hit_sealed = rec["segment_id"] == sealed_id
        outcomes[mode] = {
            "next_opened": receipt["next_opened"],
            "has_zero_row": len(zero_rows) == 1,
            "hit_sealed": hit_sealed,
        }
        check(seg_by_id(sealed_id)["state"] == "已封口", f"{mode} 刚封口段状态变了")
        check(seg_by_id(sealed_id)["frames"] == THRESHOLD, f"{mode} 刚封口段帧数变了")

    pre, only = outcomes["同时露出下一段"], outcomes["只封当前段"]
    check(pre["next_opened"] is True and only["next_opened"] is False,
          f"回执「下一段开没开」没相反：{outcomes}")
    check(pre["has_zero_row"] != only["has_zero_row"],
          f"零帧行有无没相反：{outcomes}")
    check(pre["hit_sealed"] != only["hit_sealed"],
          f"掉电是否打中刚封口段没相反：{outcomes}")


def case_full_card_preopen_keeps_sealed():
    """满卡覆盖：预开的下一段不能盖掉刚封口的那段。"""
    fresh_db()
    slots = next(c for c in client.get("/api/机位").json() if c["id"] == FRONT)["slot_count"]
    # 先用只封把卡填满（前挡起初有 2 段已封口），这样结束时没有在写段。
    set_rule(fill_mode="只封当前段")
    start(FRONT)
    for _ in range((slots - 2) * THRESHOLD):
        r = push(FRONT)
        check(r.status_code == 200, f"填充满卡失败 {r.status_code} {r.text}")
    check(len([s for s in segments(FRONT) if s["state"] == "已封口"]) == slots, "满卡状态不对")
    check(zero_frame_rows(FRONT) == [], "只封填满后不该有在写段")

    # 换成预开：下一帧新开一段（覆盖最旧），再送满。预开时不能盖掉刚封口的这段。
    set_rule(fill_mode="同时露出下一段")
    for _ in range(THRESHOLD - 1):
        r = push(FRONT)
        check(r.status_code == 200, f"满卡送帧失败 {r.status_code} {r.text}")
    check(zero_frame_rows(FRONT) == [], "满卡新段未满前不该有零帧段")
    r = push(FRONT)
    filled = r.json()
    check(filled["filled"] is True and filled["next_opened"] is True, f"满卡预开失败：{filled}")
    sealed = seg_by_id(filled["id"])
    check(sealed["state"] == "已封口", f"刚封口段被当场覆盖了：{sealed}")
    check(sealed["frames"] == THRESHOLD, f"刚封口段帧数丢了：{sealed}")
    check(sealed["index_state"] == "已提交", f"刚封口段索引被作废：{sealed}")
    nxt = filled["next_segment"]
    check(nxt["frames"] == 0 and nxt["state"] == "写入中", f"下一段不对：{nxt}")
    check(nxt["slot_no"] != sealed["slot_no"], "下一段占了刚封口段的槽")
    check(len(zero_frame_rows(FRONT)) == 1, "满卡预开后零帧行数不对")


def case_fill_failure_capacity():
    """卡满停录、无法预开：整次送满回滚到送满前。"""
    fresh_db()
    set_rule(policy="停录")
    start(REAR)
    slots = next(c for c in client.get("/api/机位").json() if c["id"] == REAR)["slot_count"]
    for i in range(1, (slots - 1) * THRESHOLD + (THRESHOLD - 1) + 1):  # 3 段封口，第 4 段 3 帧
        r = push(REAR)
        check(r.status_code == 200, f"第 {i} 帧失败 {r.status_code} {r.text}")
    cur = [s for s in segments(REAR) if s["state"] == "写入中"]
    check(len(cur) == 1 and cur[0]["frames"] == THRESHOLD - 1, f"预置状态不对：{cur}")

    r = push(REAR)  # 第 16 帧：送满后没有空槽可预开
    check(r.status_code == 409, f"卡满时送满应失败，实为 {r.status_code} {r.text}")
    after = seg_by_id(cur[0]["id"])
    check(after["frames"] == THRESHOLD - 1, f"失败后帧数没回到送满前：{after}")
    check(after["state"] == "写入中", f"失败后当前段不是写入中：{after}")
    check(after["index_state"] == "未提交", f"失败后索引被提交了：{after}")
    check(zero_frame_rows(REAR) == [], f"失败后留下零帧行：{zero_frame_rows(REAR)}")
    check(len([s for s in segments(REAR) if s["state"] == "已封口"]) == 3, "失败却多封了一段")
    check(writing_slots(REAR) and writing_slots(REAR)[0]["segment_id"] == cur[0]["id"],
          "失败后圆盘在写槽不对")


def case_rear_isolation():
    """后挡送满不能在前挡圆盘上多出一个在写槽。"""
    fresh_db()
    start(FRONT)
    start(REAR)
    for _ in range(THRESHOLD - 1):
        push(FRONT)
    front_before = writing_slots(FRONT)
    for _ in range(THRESHOLD):
        r = push(REAR)
        check(r.status_code == 200, f"后挡送帧失败 {r.status_code} {r.text}")
    check(len(writing_slots(FRONT)) == len(front_before), "后挡送满改变了前挡在写槽")
    check([s["segment_id"] for s in writing_slots(FRONT)] ==
          [s["segment_id"] for s in front_before], "前挡在写槽换段了")
    check(len(writing_slots(REAR)) == 1, "后挡自己没露出零帧段")


CASES = [
    ("预开默认", case_preopen_default),
    ("预开送满后掉电", case_preopen_power_cut),
    ("只封当前段", case_only_seal),
    ("送满瞬间 4 帧走查", case_fill_instant_walkthrough),
    ("送满中途掐断", case_interrupted_mid_fill),
    ("送满失败（卡满）", case_fill_failure_capacity),
    ("满卡预开不盖刚封口", case_full_card_preopen_keeps_sealed),
    ("后挡隔离", case_rear_isolation),
]


def invariants():
    """每场之后都要成立的通用约束。"""
    rows = client.get("/api/片段").json()
    for cid in (FRONT, REAR):
        writing = [s for s in rows if s["camera_id"] == cid and s["state"] == "写入中"]
        check(len(writing) <= 1, f"机位 {cid} 同时有 {len(writing)} 段写入中")
        slots = writing_slots(cid)
        check(len(slots) <= 1, f"机位 {cid} 圆盘有 {len(slots)} 个在写槽")
    # 零帧行只可能属于在写段（或掉电后变成的空洞段），绝不能是已封口/已覆盖
    for s in rows:
        if s["frames"] == 0:
            check(s["state"] in ("写入中", "空洞"), f"零帧行状态不对：{s}")
            check(s["index_state"] == "未提交", f"零帧行索引不该提交：{s}")


def main() -> int:
    failed = 0
    for name, fn in CASES:
        try:
            fn()
            invariants()
            print(f"[过] {name}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"[败] {name}: {exc}")
            traceback.print_exc()
    print(f"\n{len(CASES) - failed}/{len(CASES)} 过")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
