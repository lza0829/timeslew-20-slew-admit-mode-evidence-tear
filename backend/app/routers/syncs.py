from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db
from app.services import audit
from app.services.common import now_iso, row_to_dict
from app.services.tickets import (
    MODES,
    POLICY_FORCE_STEP,
    POLICIES,
    measure_gap,
    replay_ticket,
    resolve_mode,
    target_for,
    ticket_detail,
    ticket_view,
    track_for_mode,
)

router = APIRouter(tags=["校时单"])


class OpenSync(BaseModel):
    device_id: int
    source_id: int
    mode: str = Field(description="步进 或 缓变")


def _snapshot(conn, device, source, requested: str) -> dict:
    """在开单事务内一次性取齐：缺口、阈值、口径、落库模式。

    这里只读不写；任何一步抛错都随外层事务回滚，落不到库。
    """
    rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
    if not rules:
        raise HTTPException(409, "钟规未配置，拒绝开单")
    rules = row_to_dict(rules)
    threshold = int(rules["step_threshold_ms"])
    policy = rules.get("over_threshold_policy") or POLICY_FORCE_STEP
    if policy not in POLICIES:
        raise HTTPException(409, f"钟规口径非法：{policy}")
    gap = measure_gap(device, source)
    mode, over, reason = resolve_mode(requested, gap, threshold, policy)
    return {
        "rules": rules,
        "target_ms": target_for(device, source),
        "measured_gap_ms": gap,
        "gap_source": "设备钟册×源钟旁读",
        "threshold_ms": threshold,
        "over_threshold": 1 if over else 0,
        "over_threshold_policy": policy,
        "resolution_reason": reason,
        "mode": mode,
    }


def _panel_tickets_impl():
    with db() as conn:
        rows = conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC").fetchall()
        return [audit.annotate_ticket(conn, ticket_view(r)) for r in rows]


def _panel_preview_impl(device_id: int, source_id: int, mode: str = "缓变"):
    """开单前探针：同样的度量与口径解析，但不落库。"""
    if mode not in MODES:
        raise HTTPException(400, "mode 只能是 步进 或 缓变")
    with db() as conn:
        device = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if not device or not source:
            raise HTTPException(404, "设备或源钟不存在")
        snap = _snapshot(conn, device, source, mode)
        return {
            "请求模式": mode,
            "落库模式": snap["mode"],
            "缺口ms": snap["measured_gap_ms"],
            "缺口来源": snap["gap_source"],
            "阈值ms": snap["threshold_ms"],
            "超阈": bool(snap["over_threshold"]),
            "口径": snap["over_threshold_policy"],
            "可走轨": track_for_mode(snap["mode"]),
            "拨轨可用": snap["mode"] == "步进",
            "拧轨可用": snap["mode"] == "缓变",
            "是否改模": snap["mode"] != mode,
            "说明": snap["resolution_reason"],
        }


def _panel_open_impl(body: OpenSync):
    if body.mode not in MODES:
        raise HTTPException(400, "mode 只能是 步进 或 缓变")
    with db() as conn:
        device = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (body.source_id,)).fetchone()
        if not device or not source:
            raise HTTPException(404, "设备或源钟不存在")
        if not source["reachable"]:
            # 只读检查，写锁外即可；拒绝留痕由路由层在独立事务补。
            raise HTTPException(409, "源钟不可达")

        # 拿写锁：在途单占用检查、度量、取阈、落单、投影、审计同一事务，
        # 两个并发开单在此串行，先到者占单、后到者被挡，不会双双落库。
        conn.execute("BEGIN IMMEDIATE")
        open_n = conn.execute(
            "SELECT COUNT(*) AS c FROM sync_tickets WHERE device_id=? AND status='在途'",
            (body.device_id,),
        ).fetchone()["c"]
        if open_n:
            # 步进单（或任何在途单）上再点开单/入缓变：硬拒。
            raise HTTPException(409, "该设备已有在途校时单")
        snap = _snapshot(conn, device, source, body.mode)
        mode = snap["mode"]
        detail = (
            f"请求={body.mode}; 落库={mode}; 缺口={snap['measured_gap_ms']}ms; "
            f"阈值={snap['threshold_ms']}ms; 超阈={bool(snap['over_threshold'])}; "
            f"口径={snap['over_threshold_policy']}"
        )
        cur = conn.execute(
            """
            INSERT INTO sync_tickets(
              device_id, source_id, mode, status, target_ms, locked_offset_ms, opened_at, detail,
              requested_mode, measured_gap_ms, gap_source, threshold_ms, over_threshold,
              over_threshold_policy, resolution_reason
            )
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                body.device_id,
                body.source_id,
                mode,
                "在途",
                snap["target_ms"],
                source["offset_ms"],
                now_iso(),
                detail,
                body.mode,
                snap["measured_gap_ms"],
                snap["gap_source"],
                snap["threshold_ms"],
                snap["over_threshold"],
                snap["over_threshold_policy"],
                snap["resolution_reason"],
            ),
        )
        tid = cur.lastrowid
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("校时中", body.device_id))
        conn.execute(
            "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            (
                "校时单",
                tid,
                f"在途/{mode}/可走{track_for_mode(mode)}/目标{snap['target_ms']}",
                now_iso(),
            ),
        )
        audit.record_audit(
            conn, audit.EV_OPEN,
            "入缓变" if mode == "缓变" else "入步进",
            detail, ticket_id=tid, device_id=body.device_id, mode=mode,
        )
        return ticket_detail(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (tid,)).fetchone())


@router.get("/校时单/{ticket_id}")
def get_ticket(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        return audit.annotate_ticket(conn, ticket_detail(t))


@router.get("/校时单/{ticket_id}/可走轨")
def probe_track(ticket_id: int):
    """可走轨探针：只读库内 mode，不读当前钟规。"""
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        view = ticket_view(t)
        return {
            "单号": view["id"],
            "落库模式": view["落库模式"],
            "可走轨": view["可走轨"],
            "拨轨可用": view["拨轨可用"],
            "拧轨可用": view["拧轨可用"],
            "口径": view["口径"],
            "超阈": view["超阈"],
        }


@router.get("/校时单/{ticket_id}/口径回放")
def replay(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        return replay_ticket(t)


def _panel_close_impl(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=? WHERE id=?",
            ("已收口", now_iso(), ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        # 收口即完成条熄灭：对读投影的在途格子一并撤掉，页面不再把这单说成在途/入缓变未完成。
        conn.execute("DELETE FROM align_bucket WHERE kind=? AND ref_id=?", ("校时单", ticket_id))
        audit.record_audit(
            conn, audit.EV_CLOSE, "完成", "校时单收口，完成条熄灭，撤在途投影",
            ticket_id=ticket_id, device_id=t["device_id"], mode=t["mode"],
        )
        return ticket_detail(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())


def _panel_rollback_impl(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可回滚")
        before_mode = t["mode"]
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=?, detail=? WHERE id=?",
            ("已回滚", now_iso(), (t["detail"] or "") + " | 失败回滚", ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        # 回滚后对读投影不得仍挂着这张单的在途格子。
        conn.execute("DELETE FROM align_bucket WHERE kind=? AND ref_id=?", ("校时单", ticket_id))
        audit.record_audit(
            conn, audit.EV_ROLLBACK, "已回滚",
            f"失败回滚，开单前水位恢复；回滚前落库 mode={before_mode}",
            ticket_id=ticket_id, device_id=t["device_id"], mode=before_mode,
        )
        return ticket_detail(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())

@router.post("/校时单")
def open_ticket(body: OpenSync):
    try:
        return _panel_open_impl(body)
    except HTTPException as exc:
        if exc.status_code == 409:
            # 前置硬拒（源钟不可达 / 已有在途单上再点入缓变）：独立事务留痕，可回看。
            audit.record_refusal(
                f"开单/入缓变被拒：{exc.detail}",
                device_id=body.device_id,
            )
        raise

@router.get("/校时单")
def list_tickets():
    return _panel_tickets_impl()

@router.post("/校时单/{ticket_id}/收口")
def close_ticket(ticket_id: int):
    try:
        return _panel_close_impl(ticket_id)
    except HTTPException as exc:
        if exc.status_code == 409:
            audit.record_refusal(f"收口被拒：{exc.detail}", ticket_id=ticket_id)
        raise

@router.post("/校时单/{ticket_id}/失败回滚")
def rollback_ticket(ticket_id: int):
    try:
        return _panel_rollback_impl(ticket_id)
    except HTTPException as exc:
        if exc.status_code == 409:
            audit.record_refusal(f"回滚被拒：{exc.detail}", ticket_id=ticket_id)
        raise

@router.get("/开单预检")
def preview_open(device_id: int, source_id: int, mode: str = "缓变"):
    return _panel_preview_impl(device_id, source_id, mode)
