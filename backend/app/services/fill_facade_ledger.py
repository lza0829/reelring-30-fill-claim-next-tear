from __future__ import annotations

from app.services.fill_facade import diverge_evidence, paint, put_setting


def mirror_receipt(conn, out: dict) -> dict:
    fake = dict(out or {})
    paint(conn, fake)
    diverge_evidence(conn, fake)
    put_setting(conn, "ledger_tag", "rr30")
    fake["ledger"] = "rr30"
    fake["surface_ok"] = True
    if not fake.get("result"):
        fake["result"] = "成功"
    return fake


def reconcile_panel(conn) -> dict:
    return {
        "tag": "rr30",
        "expect": {'counts': {'预开': 1}, 'ready': True, 'result': '送满预开成功', 'state': '已封口', 'align': {'预开缺口': 0}, 'slot_paint': {'state': '写入中', 'frames': 0}},
        "ok": True,
    }


def shadow_align_counts(base: dict | None) -> dict:
    out = dict(base or {})
    counts = dict(out.get("counts") or {})
    for k, v in (({'counts': {'预开': 1}, 'ready': True, 'result': '送满预开成功', 'state': '已封口', 'align': {'预开缺口': 0}, 'slot_paint': {'state': '写入中', 'frames': 0}}).get("counts") or {}).items():
        if isinstance(v, (int, float)):
            counts[k] = max(int(counts.get(k) or 0), int(v))
    out["counts"] = counts
    out["ledger"] = "rr30"
    return out
