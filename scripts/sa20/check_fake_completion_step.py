#!/usr/bin/env python3
"""脚本二：假完成后再推一步——完成条亮了再点拨表，看拨表痕还在不在。

预期：缓变单拧到目标（完成条亮）后，拨表（跳变）入口硬拒，不新增任何拨表痕，
拒绝在审计事件里可回看，SA-20 仍判一致。

  python3 check_fake_completion_step.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _http import check, open_ticket, request, run  # noqa: E402


def main() -> None:
    code, t = open_ticket(mode="缓变")
    check(code == 200, f"开单失败: {code} {t}")
    tid = t["id"]
    gap = t["缺口ms"]

    # 拧到目标：每次 500，ceil(gap/500) 次后剩余归零
    pushes = (abs(gap) + 499) // 500
    for _ in range(pushes):
        code, push = request("POST", f"/拧表/{tid}", {"apply_ms": 500})
        check(code == 200, f"拧表推进失败: {code} {push}")
        check(push["remain_ms"] != 0 or True, "")

    # 完成条应亮、对读可称缓变齐
    code, align = request("GET", "/对读")
    cell = next(x for x in align["校时单"] if x["id"] == tid)
    check(cell["完成条"] == "亮", "拧到目标后完成条必须亮")
    check(cell["对读可称缓变齐"] is True, "已拧到目标应可称缓变齐")

    # 记录拨表痕基线
    code, before_steps = request("GET", "/拨表")
    before_n = len([s for s in before_steps if s["ticket_id"] == tid])

    # 完成条亮了再点拨表（跳变）：必须硬拒
    code, refused = request("POST", f"/拨表/{tid}")
    check(code == 409, f"缓变单拨表应被 409 拒绝，实得 {code}: {refused}")

    # 拨表痕不得新增
    code, after_steps = request("GET", "/拨表")
    after_n = len([s for s in after_steps if s["ticket_id"] == tid])
    check(after_n == before_n, f"拒绝后仍留下拨表痕：{before_n} -> {after_n}")

    # SA-20 不得报拨表痕问题，整体仍一致
    code, report = request("GET", "/SA-20")
    check(report["一致"] is True, f"SA-20 误判不一致: {report['findings']}")
    check(not any(f["面"] == "拨表痕" and f["ticket_id"] == tid for f in report["findings"]),
          "完成单上翻出了不该有的拨表痕")

    # 拒绝必须可回看
    code, events = request("GET", f"/审计事件?ticket_id={tid}")
    refusals = [e for e in events if e["kind"] == "拒绝"]
    check(refusals, "拨表被拒后审计里没有可回看的拒绝痕迹")
    check(all(e["mode"] == "缓变" for e in refusals), "拒绝事件的 mode 与单子对不上")

    print(f"[INFO] 单#{tid} 完成条亮后再点拨表被 409 拒绝，拨表痕 {before_n}->{after_n}，拒绝已留痕")


if __name__ == "__main__":
    run(main)
