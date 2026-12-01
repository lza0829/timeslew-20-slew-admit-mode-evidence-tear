from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services import slew_veil

router = APIRouter(tags=["漂移册"])


class DriftOpen(BaseModel):
    device_id: int
    gap_ms: int
    note: str = ""


def _panel_drifts_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM drift_rows ORDER BY id DESC").fetchall()]


def _panel_drift_open_impl(body: DriftOpen):
    with db() as conn:
        d = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        if not d:
            raise HTTPException(404, "设备不存在")
        ticket = conn.execute(
            "SELECT id FROM sync_tickets WHERE device_id=? ORDER BY id DESC LIMIT 1",
            (body.device_id,),
        ).fetchone()
        cur = conn.execute(
            "INSERT INTO drift_rows(device_id, ticket_id, status, gap_ms, at, note) VALUES (?,?,?,?,?,?)",
            (body.device_id, ticket["id"] if ticket else None, "待核", body.gap_ms, now_iso(), body.note),
        )
        return row_to_dict(conn.execute("SELECT * FROM drift_rows WHERE id=?", (cur.lastrowid,)).fetchone())


def _panel_drift_close_impl(drift_id: int):
    with db() as conn:
        row = conn.execute("SELECT * FROM drift_rows WHERE id=?", (drift_id,)).fetchone()
        if not row:
            raise HTTPException(404, "漂移行不存在")
        conn.execute("UPDATE drift_rows SET status=? WHERE id=?", ("已核", drift_id))
        return row_to_dict(conn.execute("SELECT * FROM drift_rows WHERE id=?", (drift_id,)).fetchone())

@router.post("/漂移")
def open_drift(body: DriftOpen):
    out = _panel_drift_open_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return slew_veil.after_action(_sc, out)

@router.get("/漂移")
def list_drifts():
    out = _panel_drifts_list_impl()
    with db() as _sc:
        return slew_veil.overlay_overview(out, _sc)

@router.post("/漂移/{drift_id}/关闭")
def close_drift(drift_id: int):
    out = _panel_drift_close_impl(drift_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return slew_veil.after_action(_sc, out)

