#!/usr/bin/env python3
"""脚本三：入缓变与改钟规交错——撞车做到一半失败时，mode 退回开单前水位。

覆盖：
  1. 改阈与开单交错，成的那张 mode/可走轨自洽，败的不留半截；
  2. 失败回滚后对读不挂在途格、设备可重新开单（mode 回到开单前水位）；
  3. 未完成项未结时，对读模式格不能自称已缓变齐；
  4. 步进单误点继续拒绝并留痕。

  python3 check_slew_rules_interleave.py
"""
from __future__ import annotations

import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _http import check, open_ticket, request, rollback, run, set_policy  # noqa: E402


def main() -> None:
    set_policy("强制步进", threshold=3000)

    # 1) 并发：一个线程开缓变单，另一个线程改阈值
    outcome = {}

    def opener():
        outcome["open"] = open_ticket(mode="缓变")

    def editor():
        outcome["rules"] = request("PATCH", "/钟规", {"step_threshold_ms": 4000})

    t1 = threading.Thread(target=opener)
    t2 = threading.Thread(target=editor)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    rcode, rbody = outcome["rules"]
    check(rcode == 200, f"改阈值失败: {rcode} {rbody}")
    ocode, obody = outcome["open"]
    check(ocode == 200, f"开单应成功（单写口串行）: {ocode} {obody}")
    # 无论读到 3000 还是 4000 阈值，mode 与可走轨必须同号
    if obody["落库模式"] == "步进":
        check(obody["可走轨"] == "拨表" and obody["拧轨可用"] is False, "步进单轨号对不上")
    else:
        check(obody["落库模式"] == "缓变" and obody["可走轨"] == "拧表", "缓变单轨号对不上")
    tid = obody["id"]

    # 在途单只能有一张，没有半截
    code, listed = request("GET", "/校时单")
    in_flight = [x for x in listed if x["status"] == "在途"]
    check(len(in_flight) == 1, f"在途单数应为 1，实得 {len(in_flight)}")

    # 2) 未完成项未结，对读不得自称缓变齐
    if obody["落库模式"] == "缓变":
        code, push = request("POST", f"/拧表/{tid}", {"apply_ms": 500})
        check(code == 200, f"拧表推进失败: {code} {push}")
    code, align = request("GET", "/对读")
    cell = next(x for x in align["校时单"] if x["id"] == tid)
    if obody["落库模式"] == "缓变":
        check(cell["入缓变未完成"] is True, "缓变在途未拧完，未完成项必须亮")
        check(align["对读可称缓变齐"] is False, "未完成项挂着不能自称缓变齐")

    # 3) 失败回滚：mode 水位回到开单前，在途格撤、设备空闲、可重开
    code, rb = rollback(tid)
    check(code == 200, f"回滚失败: {code} {rb}")
    code, align2 = request("GET", "/对读")
    ghost = [b for b in align2["投影桶"] if b["kind"] == "校时单" and b["ref_id"] == tid]
    check(not ghost, "回滚后对读仍挂着在途投影格")
    code, dev = request("GET", "/设备/1")
    check(dev["sync_state"] == "空闲", "回滚后设备未回到空闲（开单前水位）")

    code, t2body = open_ticket(mode="缓变")
    check(code == 200, f"回滚后应能重新开单: {code} {t2body}")
    check(t2body["id"] != tid, "重新开单应生成新单号")

    # 4) 步进单误点继续拒绝并留痕。先把重开的单回滚释放设备，再在干净设备 2 上造步进单
    # （设备2 缺口约 900ms，阈值压到 500 才超阈；设备1 已被前面的拧表改变缺口，不在这里复用）。
    code, rb2 = rollback(t2body["id"])
    check(code == 200, f"重开单回滚失败: {code} {rb2}")
    set_policy("强制步进", threshold=500)
    code, step_ticket = open_ticket(device_id=2, mode="缓变")
    check(code == 200 and step_ticket["落库模式"] == "步进",
          f"未能准备步进单: {code} {step_ticket}")
    code, refused = request("POST", f"/拧表/{step_ticket['id']}", {"apply_ms": 500})
    check(code == 409, f"步进单误点拧表应被拒: {code} {refused}")
    code, events = request("GET", f"/审计事件?ticket_id={step_ticket['id']}")
    check(any(e["kind"] == "拒绝" for e in events), "步进单误点拒绝后没有留痕")

    print(f"[INFO] 交错后单#{tid} mode/轨自洽，回滚恢复开单前水位，步进单#{step_ticket['id']}误点已拒绝留痕")


if __name__ == "__main__":
    run(main)
