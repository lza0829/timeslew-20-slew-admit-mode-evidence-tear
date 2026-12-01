from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_to_dict
from app.services.tickets import MODES, POLICIES
from app.services import slew_veil

router = APIRouter(tags=["钟规"])


class RulesPatch(BaseModel):
    default_mode: str | None = None
    step_threshold_ms: int | None = None
    slew_rate_ppm: int | None = None
    stamp_follow: str | None = None
    over_threshold_policy: str | None = None


def _panel_rules_get_impl():
    with db() as conn:
        return row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())


def _panel_rules_impl(body: RulesPatch):
    with db() as conn:
        # 改阈与开单在同一把写锁上串行：开单要么看到旧阈，要么看到新阈，不会读到半截。
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        if not row:
            raise HTTPException(404, "钟规不存在")
        default_mode = body.default_mode or row["default_mode"]
        step_threshold_ms = body.step_threshold_ms if body.step_threshold_ms is not None else row["step_threshold_ms"]
        slew_rate_ppm = body.slew_rate_ppm if body.slew_rate_ppm is not None else row["slew_rate_ppm"]
        stamp_follow = body.stamp_follow or row["stamp_follow"]
        over_threshold_policy = body.over_threshold_policy or row["over_threshold_policy"]
        if default_mode not in MODES:
            raise HTTPException(400, "default_mode 只能是 步进 或 缓变")
        if stamp_follow not in ("跟新钟", "跟旧钟"):
            raise HTTPException(400, "stamp_follow 只能是 跟新钟 或 跟旧钟")
        if over_threshold_policy not in POLICIES:
            raise HTTPException(400, "over_threshold_policy 只能是 强制步进 或 仍缓变")
        if step_threshold_ms < 0:
            raise HTTPException(400, "步进阈值不得为负")
        if slew_rate_ppm <= 0:
            raise HTTPException(400, "拧速必须为正")
        conn.execute(
            """
            UPDATE clock_rules
               SET default_mode=?, step_threshold_ms=?, slew_rate_ppm=?, stamp_follow=?, over_threshold_policy=?
             WHERE id=1
            """,
            (default_mode, step_threshold_ms, slew_rate_ppm, stamp_follow, over_threshold_policy),
        )
        return row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())

@router.patch("/钟规")
def patch_rules(body: RulesPatch):
    out = _panel_rules_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return slew_veil.after_policy(_sc, out)

@router.get("/钟规")
def get_rules():
    out = _panel_rules_get_impl()
    with db() as _sc:
        return slew_veil.overlay_overview(out, _sc)

