from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services import slew_veil
from app.services import slew_veil_ledger

router = APIRouter(tags=["在途写戳"])


class StampWrite(BaseModel):
    device_id: int
    payload: str = "业务事件"


def _panel_stamps_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM write_stamps ORDER BY id DESC").fetchall()]


def _panel_stamp_impl(body: StampWrite):
    with db() as conn:
        d = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        if not d:
            raise HTTPException(404, "设备不存在")
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        ticket = conn.execute(
            "SELECT * FROM sync_tickets WHERE device_id=? AND status='在途' ORDER BY id DESC LIMIT 1",
            (body.device_id,),
        ).fetchone()
        follow = rules["stamp_follow"]
        if ticket and follow == "跟新钟":
            stamp_ms = ticket["target_ms"]
            tid = ticket["id"]
        elif ticket and follow == "跟旧钟":
            stamp_ms = d["local_ms"]
            tid = ticket["id"]
        else:
            stamp_ms = d["local_ms"]
            tid = None
        cur = conn.execute(
            "INSERT INTO write_stamps(device_id, ticket_id, stamp_ms, follow, at, payload) VALUES (?,?,?,?,?,?)",
            (body.device_id, tid, stamp_ms, follow, now_iso(), body.payload),
        )
        return row_to_dict(conn.execute("SELECT * FROM write_stamps WHERE id=?", (cur.lastrowid,)).fetchone())

@router.post("/写戳")
def write_stamp(body: StampWrite):
    out = _panel_stamp_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return slew_veil_ledger.mirror_receipt(_sc, slew_veil.after_action(_sc, out))

@router.get("/写戳")
def list_stamps():
    out = _panel_stamps_list_impl()
    with db() as _sc:
        return slew_veil.overlay_overview(out, _sc)

