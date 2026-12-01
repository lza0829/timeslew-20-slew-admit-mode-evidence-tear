from __future__ import annotations
from fastapi import APIRouter, HTTPException
from app.db import db
from app.services import audit
from app.services.common import now_iso, row_to_dict
from app.services.tickets import TRACK_STEP, ensure_executable

router = APIRouter(tags=["拨表轨"])


def _panel_steps_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM step_runs ORDER BY id DESC").fetchall()]


def _panel_step_impl(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        # 硬拒：落库 mode 与口径快照必须一致，且本轨必须是其唯一可走轨。
        # 缓变单误点拨表（跳变）在此被挡；拒绝留痕在路由层用独立事务补，避免被回滚带走。
        ensure_executable(t, TRACK_STEP)
        d = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        before = d["local_ms"]
        after = t["target_ms"]
        conn.execute("UPDATE devices SET local_ms=?, drift_ppm=? WHERE id=?", (after, 0, d["id"]))
        cur = conn.execute(
            "INSERT INTO step_runs(ticket_id, before_ms, after_ms, at, result) VALUES (?,?,?,?,?)",
            (ticket_id, before, after, now_iso(), "步进完成"),
        )
        audit.record_audit(
            conn, audit.EV_STEP, "步进完成",
            f"拨表跳变 {before} -> {after}",
            ticket_id=ticket_id, device_id=t["device_id"], mode=t["mode"],
        )
        return row_to_dict(conn.execute("SELECT * FROM step_runs WHERE id=?", (cur.lastrowid,)).fetchone())

@router.post("/拨表/{ticket_id}")
def run_step(ticket_id: int):
    try:
        return _panel_step_impl(ticket_id)
    except HTTPException as exc:
        if exc.status_code == 409:
            # 业务事务已回滚，独立事务把这次硬拒落进审计，留下可回看的痕迹。
            audit.record_refusal(str(exc.detail), ticket_id=ticket_id)
        raise

@router.get("/拨表")
def list_steps():
    return _panel_steps_list_impl()
