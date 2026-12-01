from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import audit
from app.services.common import now_iso, row_to_dict
from app.services.tickets import (
    POLICY_FORCE_STEP,
    POLICY_KEEP_SLEW,
    measure_gap,
    resolve_mode,
    ticket_view,
    track_for_mode,
)

router = APIRouter(tags=["对读屏"])


def _gap_matrix(conn, devices, sources, rules) -> list[dict]:
    """设备钟册 × 源钟旁读 的缺口，对照钟规阈值，给出两侧口径各自会落成什么。

    只读推演：不落单，不改设备状态，用于开单前「先看再点」。
    """
    threshold = int(rules["step_threshold_ms"])
    rows = []
    for d in devices:
        for s in sources:
            if not s["reachable"]:
                continue
            gap = measure_gap(d, s)
            over = abs(gap) > threshold
            step_mode, _, _ = resolve_mode("缓变", gap, threshold, POLICY_FORCE_STEP)
            keep_mode, _, _ = resolve_mode("缓变", gap, threshold, POLICY_KEEP_SLEW)
            rows.append(
                {
                    "设备": d["id"],
                    "设备名": d["name"],
                    "源钟": s["id"],
                    "源钟名": s["name"],
                    "缺口ms": gap,
                    "阈值ms": threshold,
                    "超阈": over,
                    "强制步进口径落库": step_mode,
                    "强制步进口径可走轨": track_for_mode(step_mode),
                    "仍缓变口径落库": keep_mode,
                    "仍缓变口径可走轨": track_for_mode(keep_mode),
                }
            )
    return rows


def _panel_align_impl():
    with db() as conn:
        devices = [row_to_dict(r) for r in conn.execute("SELECT * FROM devices ORDER BY id").fetchall()]
        sources = [row_to_dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY id").fetchall()]
        rules = row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())
        ticket_rows = conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC LIMIT 20").fetchall()
        # 模式格只由库内 mode 推导，并叠加真实完成条/入缓变未完成标注。
        tickets = [audit.annotate_ticket(conn, ticket_view(r)) for r in ticket_rows]
        stamps = [row_to_dict(r) for r in conn.execute("SELECT * FROM write_stamps ORDER BY id DESC LIMIT 20").fetchall()]
        drifts = [row_to_dict(r) for r in conn.execute("SELECT * FROM drift_rows ORDER BY id DESC LIMIT 20").fetchall()]
        bucket = [row_to_dict(r) for r in conn.execute("SELECT * FROM align_bucket ORDER BY id DESC LIMIT 30").fetchall()]
        gap_matrix = _gap_matrix(conn, devices, sources, rules)
        # refresh device projections（不碰校时单格子：在途格随开单/收口/回滚事务落或撤）
        for d in devices:
            conn.execute(
                "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("设备", d["id"], f"{d['name']}:{d['local_ms']}/{d['sync_state']}", now_iso()),
            )
        open_slew_unfinished = [
            t["id"] for t in tickets if t.get("入缓变未完成")
        ]
        return {
            "钟规": rules,
            "设备": devices,
            "源钟": sources,
            "校时单": tickets,
            "写戳": stamps,
            "漂移": drifts,
            "缺口对照": gap_matrix,
            "投影桶": bucket,
            # 未完成项还挂着时，对读模式格不能自称已经缓变齐。
            "入缓变未完成项": open_slew_unfinished,
            "对读可称缓变齐": not open_slew_unfinished,
        }

@router.get("/对读")
def align_view():
    return _panel_align_impl()
