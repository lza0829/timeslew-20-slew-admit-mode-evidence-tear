#!/usr/bin/env python3
"""脚本一：核对 mode 列与拧表速率行是否一致（SA-20 主核对）。

核对顺序：先拿完成条对 mode，接着看速率行和拨表痕，最后刷新对读模式格。

  python3 check_mode_rate_consistency.py
环境变量 TIMESLEW_BASE 可指向别的服务地址。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _http import check, open_ticket, request, run, set_policy  # noqa: E402


def main() -> None:
    # 1) 开一张缓变单
    code, t = open_ticket(mode="缓变")
    check(code == 200, f"开单失败: {code} {t}")
    tid = t["id"]

    # 2) 先拿完成条对 mode（详情口）
    code, detail = request("GET", f"/校时单/{tid}")
    check(code == 200, f"读单详情失败: {code}")
    check(detail["落库模式"] == "缓变", f"mode 列不是缓变: {detail['落库模式']}")
    check(detail["完成条"] == "熄", "在途未完成时完成条不该亮")

    # 3) 接着看速率行：缓变单必须有且只有一行，速率为正、可走拧表
    code, rows = request("GET", f"/拧表速率?ticket_id={tid}")
    check(code == 200, f"读速率行失败: {code}")
    check(len(rows) == 1, f"缓变单应恰有一行速率，实得 {len(rows)}")
    rate = rows[0]
    check(rate["mode"] == "缓变" and rate["可走轨"] == "拧表", "速率行 mode/可走轨不对号")
    check(rate["rate_ppm"] > 0, "速率字段必须为正")

    # 4) 拨表痕：缓变单不应有拨表（跳变）痕
    code, report = request("GET", "/SA-20")
    check(code == 200, f"读 SA-20 失败: {code}")
    step_hits = [f for f in report["findings"] if f["ticket_id"] == tid and f["面"] == "拨表痕"]
    check(not step_hits, f"缓变单出现拨表痕: {step_hits}")

    # 5) 推一步拧表，再核速率行与剩余量
    code, push = request("POST", f"/拧表/{tid}", {"apply_ms": 500})
    check(code == 200, f"拧表推进失败: {code} {push}")
    code, rows = request("GET", f"/拧表速率?ticket_id={tid}")
    rate = rows[0]
    check(rate["拧表次数"] == 1, "拧表次数未累加")
    check(rate["remain_ms"] == detail["缺口ms"] - 500, "速率行剩余量与实际推进不符")

    # 6) 最后刷新对读模式格：mode、可走轨、未完成标注要与前面同号
    code, align = request("GET", "/对读")
    check(code == 200, f"读对读失败: {code}")
    cell = next(x for x in align["校时单"] if x["id"] == tid)
    check(cell["落库模式"] == "缓变", "对读模式格 mode 与 mode 列不一致")
    check(cell["可走轨"] == "拧表", "对读模式格可走轨与 mode 不一致")
    check(cell["入缓变未完成"] is True, "未拧到目标时入缓变未完成项必须亮着")
    check(align["对读可称缓变齐"] is False, "未完成项挂着时对读不得自称缓变齐")

    # 7) 对照：超阈强制步进口径下，步进单不得出现在速率行（用干净设备 2）
    set_policy("强制步进", threshold=500)
    code, step_ticket = open_ticket(device_id=2, mode="缓变")
    check(code == 200 and step_ticket["落库模式"] == "步进", "强制步进口径落库不符合预期")
    code, step_rows = request("GET", f"/拧表速率?ticket_id={step_ticket['id']}")
    check(step_rows == [], f"步进单不得占拧表速率行: {step_rows}")

    print(f"[INFO] 单#{tid} mode=缓变 与速率行/拨表痕/对读格全程同号；步进对照单# {step_ticket['id']} 无速率行")


if __name__ == "__main__":
    run(main)
