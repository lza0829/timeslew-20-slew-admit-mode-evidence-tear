from __future__ import annotations

from app.services.common import row_to_dict

MODES = ("步进", "缓变")
POLICY_FORCE_STEP = "强制步进"
POLICY_KEEP_SLEW = "仍缓变"
POLICIES = (POLICY_FORCE_STEP, POLICY_KEEP_SLEW)

TRACK_STEP = "拨表"
TRACK_SLEW = "拧表"


def track_for_mode(mode: str | None) -> str | None:
    """落库模式决定唯一可走执行轨：步进→拨表，缓变→拧表。"""
    if mode == "步进":
        return TRACK_STEP
    if mode == "缓变":
        return TRACK_SLEW
    return None


def measure_gap(device, source) -> int:
    """本地相对源钟的缺口，带符号：设备本地钟 - 源钟真值。

    源钟真值 = 设备参考钟(ref_ms) 叠加源钟旁读偏移(offset_ms)——源钟越正，
    设备相对源钟就慢得越多，因此缺口 = ref_ms + offset_ms - local_ms。
    正缺口=本地慢，负缺口=本地快。这一步不读钟规，只做设备×源钟的度量。
    """
    ref = device["ref_ms"]
    if ref is None:
        ref = device["local_ms"]
    target = int(ref) + int(source["offset_ms"])
    return target - int(device["local_ms"])


def target_for(device, source) -> int:
    """对齐目标钟：源钟旁读偏移叠到设备参考钟上。"""
    ref = device["ref_ms"]
    if ref is None:
        ref = device["local_ms"]
    return int(ref) + int(source["offset_ms"])


def resolve_mode(requested: str, gap_ms: int, threshold_ms: int, policy: str) -> tuple[str, bool, str]:
    """按钟规口径把「请求模式」解析成「落库模式」。

    超阈是唯一分叉点：
      - 口径=强制步进：超阈时一律落成步进（即便请求缓变）；
      - 口径=仍缓变：超阈时仍按请求落库，不得暗中改成步进。
    未超阈时两侧口径都不改请求。
    """
    if policy not in POLICIES:
        raise ValueError(f"未知超阈口径: {policy}")
    if requested not in MODES:
        raise ValueError(f"未知请求模式: {requested}")

    over = abs(int(gap_ms)) > int(threshold_ms)
    if over and policy == POLICY_FORCE_STEP:
        return "步进", True, "缺口超阈，口径=强制步进，落库步进"
    if over:
        return requested, True, "缺口超阈，口径=仍缓变，按请求落库"
    return requested, False, "缺口未超阈，按请求落库"


def ticket_view(row) -> dict:
    """单张校时单的读侧投影：落库 mode 与可走轨只由库内 mode 推导。"""
    d = row_to_dict(row)
    if not d:
        return {}
    requested = d.get("requested_mode") or d.get("mode")
    mode = d.get("mode")
    over = d.get("over_threshold")
    track = track_for_mode(mode)
    mismatch = ticket_consistency_error(d)
    return {
        **d,
        "请求模式": requested,
        "落库模式": mode,
        "缺口ms": d.get("measured_gap_ms"),
        "阈值ms": d.get("threshold_ms"),
        "超阈": None if over is None else bool(over),
        "口径": d.get("over_threshold_policy"),
        "可走轨": track,
        "拨轨可用": track == TRACK_STEP,
        "拧轨可用": track == TRACK_SLEW,
        "是否改模": requested != mode,
        "口径一致": mismatch is None,
        "错账": mismatch,
        "口径说明": d.get("resolution_reason"),
    }


def replay_ticket(row) -> dict:
    """用库内快照重放「超阈后这张单是步进还是缓变」。

    不读取当前钟规，因此事后改阈/改口径不会改写历史单的结论。
    """
    d = row_to_dict(row)
    if not d:
        return {}
    base = {
        "单号": d.get("id"),
        "落库模式": d.get("mode"),
        "可走轨": track_for_mode(d.get("mode")),
    }
    required = ("requested_mode", "measured_gap_ms", "threshold_ms", "over_threshold_policy")
    if any(d.get(k) is None for k in required):
        return {
            **base,
            "可重放": False,
            "说明": "旧单缺少口径快照，无法重放",
        }
    try:
        recomputed, over, reason = resolve_mode(
            d["requested_mode"],
            d["measured_gap_ms"],
            d["threshold_ms"],
            d["over_threshold_policy"],
        )
    except ValueError as exc:
        return {**base, "可重放": False, "说明": str(exc)}
    return {
        **base,
        "可重放": True,
        "请求模式": d["requested_mode"],
        "缺口ms": d["measured_gap_ms"],
        "阈值ms": d["threshold_ms"],
        "口径": d["over_threshold_policy"],
        "超阈": over,
        "重算落库模式": recomputed,
        "重放一致": recomputed == d.get("mode") and bool(over) == bool(d.get("over_threshold")),
        "说明": reason,
    }


def ticket_detail(row) -> dict:
    return {**ticket_view(row), "口径回放": replay_ticket(row)}


def ticket_consistency_error(row) -> str | None:
    """核对单子的口径快照与落库 mode；不一致即视为错账，拒绝再走任一轨。"""
    d = row_to_dict(row)
    if not d:
        return "校时单不存在"
    policy = d.get("over_threshold_policy")
    if not policy:
        return None
    try:
        expected, over, _ = resolve_mode(
            d.get("requested_mode") or d.get("mode"),
            d.get("measured_gap_ms") if d.get("measured_gap_ms") is not None else 0,
            d.get("threshold_ms") if d.get("threshold_ms") is not None else 0,
            policy,
        )
    except ValueError as exc:
        return str(exc)
    if expected != d.get("mode"):
        return f"口径与落库模式不一致：按口径应落「{expected}」，实落「{d.get('mode')}」"
    if over and bool(d.get("over_threshold")) != True:
        return "超阈标记与口径快照不一致"
    return None


def ensure_executable(row, track: str) -> None:
    """执行轨入口的统一硬拒：先核口径，再核可走轨。"""
    from fastapi import HTTPException

    err = ticket_consistency_error(row)
    if err:
        raise HTTPException(409, err)
    mode = row_to_dict(row).get("mode")
    if track_for_mode(mode) != track:
        raise HTTPException(409, f"本单落库模式为「{mode}」，{track}轨不可用")
