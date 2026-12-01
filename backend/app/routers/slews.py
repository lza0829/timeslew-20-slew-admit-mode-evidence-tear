from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services import audit
from app.services.common import now_iso, row_to_dict
from app.services.tickets import TRACK_SLEW, ensure_executable

router = APIRouter(tags=["拧表轨"])


class SlewTick(BaseModel):
    apply_ms: int = 500


def _panel_slews_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM slew_runs ORDER BY id DESC").fetchall()]


def _panel_slew_impl(ticket_id: int, body: SlewTick):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        # 硬拒：超阈落库步进的单不得再走拧表轨；拒绝留痕在路由层用独立事务补。
        ensure_executable(t, TRACK_SLEW)
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        d = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        remain = t["target_ms"] - d["local_ms"]
        delta = body.apply_ms if remain >= 0 else -body.apply_ms
        if abs(delta) > abs(remain):
            delta = remain
        new_local = d["local_ms"] + delta
        new_remain = t["target_ms"] - new_local
        conn.execute("UPDATE devices SET local_ms=? WHERE id=?", (new_local, d["id"]))
        cur = conn.execute(
            "INSERT INTO slew_runs(ticket_id, rate_ppm, remain_ms, at, result) VALUES (?,?,?,?,?)",
            (ticket_id, rules["slew_rate_ppm"], new_remain, now_iso(), "拧表推进"),
        )
        audit.record_audit(
            conn, audit.EV_SLEW, "拧表推进",
            f"按 {rules['slew_rate_ppm']}ppm 拧 {delta}ms，剩余 {new_remain}ms",
            ticket_id=ticket_id, device_id=t["device_id"], mode=t["mode"],
        )
        return row_to_dict(conn.execute("SELECT * FROM slew_runs WHERE id=?", (cur.lastrowid,)).fetchone())

@router.post("/拧表/{ticket_id}")
def run_slew(ticket_id: int, body: SlewTick):
    try:
        return _panel_slew_impl(ticket_id, body)
    except HTTPException as exc:
        if exc.status_code == 409:
            # 业务事务已回滚，独立事务把这次硬拒落进审计，留下可回看的痕迹。
            audit.record_refusal(str(exc.detail), ticket_id=ticket_id)
        raise

@router.get("/拧表")
def list_slews():
    return _panel_slews_list_impl()
