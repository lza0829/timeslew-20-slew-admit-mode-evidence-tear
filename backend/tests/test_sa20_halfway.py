"""SA-20 半截场面：入缓变与改阈值撞车、做到一半失败、假完成后再推、两套说法只能留一套。
"""
from __future__ import annotations

import threading

import pytest


def set_policy(c, policy: str, threshold: int | None = None):
    body = {"over_threshold_policy": policy}
    if threshold is not None:
        body["step_threshold_ms"] = threshold
    assert c.patch("/api/钟规", json=body).status_code == 200


def open_ticket(c, device_id=1, source_id=1, mode="缓变"):
    return c.post("/api/校时单", json={"device_id": device_id, "source_id": source_id, "mode": mode})


class TestInterleaveOpenAndThreshold:
    def test_threshold_edit_colliding_with_open_rolls_back_to_pre_open_mode(self, client):
        """改阈值和入缓变写口撞在一起、做到一半失败：mode 退回开单前水位。"""
        set_policy(client, "强制步进", threshold=3000)
        from app.routers import syncs
        from app.services import audit

        real_snapshot = syncs._snapshot

        def flaky_snapshot(conn, device, source, requested):
            snap = real_snapshot(conn, device, source, requested)
            raise RuntimeError("改阈值撞车，度量后落单前失败")

        # 让开单在同一事务内、落单之前炸掉，模拟写到一半失败。
        syncs._snapshot = flaky_snapshot
        try:
            with pytest.raises(RuntimeError):
                open_ticket(client)
        finally:
            syncs._snapshot = real_snapshot

        # 没有半截单、没有在途投影、设备仍空闲。
        tickets = client.get("/api/校时单").json()
        assert tickets == []
        assert client.get("/api/设备/1").json()["sync_state"] == "空闲"
        align = client.get("/api/对读").json()
        assert "在途" not in str(align["投影桶"])
        # 失败的开单不留成功审计（开单事件随事务回滚）；改钟规事件是此前 set_policy 留下的。
        events = client.get("/api/审计事件").json()
        assert all(e["kind"] != "开单" for e in events)

    def test_concurrent_open_and_rules_edit_never_half_mode(self, client):
        """并发开单与改阈：成的那张 mode/可走轨必须自洽，败的那张不落库。"""
        set_policy(client, "强制步进", threshold=3000)
        out = {}

        def opener():
            r = open_ticket(client)
            out["open"] = (r.status_code, r.json() if r.status_code == 200 else r.text)

        def editor():
            r = client.patch("/api/钟规", json={"step_threshold_ms": 4000})
            out["rules"] = r.status_code

        t1 = threading.Thread(target=opener)
        t2 = threading.Thread(target=editor)
        t1.start(); t2.start()
        t1.join(); t2.join()

        assert out["rules"] == 200
        code, body = out["open"]
        assert code == 200
        # 无论读到旧阈(3000→步进)还是新阈(4000→缓变)，mode 与可走轨必须同号。
        if body["落库模式"] == "步进":
            assert body["可走轨"] == "拨表" and body["拧轨可用"] is False
        else:
            assert body["落库模式"] == "缓变" and body["可走轨"] == "拧表"
        open_rows = [x for x in client.get("/api/校时单").json() if x["status"] == "在途"]
        assert len(open_rows) == 1


class TestRollbackRestoresPreOpen:
    def test_rollback_mode_returns_to_pre_open_waterline(self, client):
        """半截场面再跑一遍：回滚后 mode 水位回到开单前，在途格撤、设备可重开。"""
        set_policy(client, "强制步进", threshold=3000)
        t = open_ticket(client).json()
        assert t["落库模式"] == "步进"
        rb = client.post(f"/api/校时单/{t['id']}/失败回滚")
        assert rb.status_code == 200
        rolled = rb.json()
        assert rolled["status"] == "已回滚"
        # 对读不再挂这张单的在途格
        align = client.get("/api/对读").json()
        assert all(not (b["kind"] == "校时单" and b["ref_id"] == t["id"]) for b in align["投影桶"])
        # 设备回到空闲，可按当前钟规重新开单
        assert client.get("/api/设备/1").json()["sync_state"] == "空闲"
        t2 = open_ticket(client).json()
        assert t2["id"] != t["id"] and t2["status"] == "在途"

    def test_rollback_keeps_run_traces_as_evidence_but_clears_projection(self, client):
        """回滚撤投影但不毁执行痕：拧表/拨表记录保留作审计证据。"""
        t = open_ticket(client).json()
        client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        client.post(f"/api/校时单/{t['id']}/失败回滚")
        slews = client.get("/api/拧表").json()
        assert any(s["ticket_id"] == t["id"] for s in slews)
        align = client.get("/api/对读").json()
        assert all(not (b["kind"] == "校时单" and b["ref_id"] == t["id"]) for b in align["投影桶"])


class TestFakeCompletion:
    def test_pushed_step_after_lit_bar_leaves_no_phantom_step_trace(self, client):
        """完成条亮了再推一步：缓变单上不得留下拨表（跳变）痕。"""
        t = open_ticket(client).json()
        # 拧到目标，完成条亮
        for _ in range(7):
            client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        cell = next(x for x in client.get("/api/对读").json()["校时单"] if x["id"] == t["id"])
        assert cell["完成条"] == "亮" and cell["对读可称缓变齐"] is True
        # 再点拨表：硬拒，step_runs 不得新增
        r = client.post(f"/api/拨表/{t['id']}")
        assert r.status_code == 409
        report = client.get("/api/SA-20").json()
        assert report["一致"] is True
        assert all(f["面"] != "拨表痕" for f in report["findings"])

    def test_unfinished_completion_cannot_count_as_slew_entered_done(self, client):
        """未完成项还挂着时，这条完成不能拿来当已经入了缓变（齐）。"""
        t = open_ticket(client).json()
        client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        align = client.get("/api/对读").json()
        cell = next(x for x in align["校时单"] if x["id"] == t["id"])
        assert cell["入缓变"] is True and cell["入缓变完成"] is False
        assert cell["完成条"] == "熄"
        assert align["对读可称缓变齐"] is False


class TestSingleStoryReconcile:
    """账收回来只走一套说法：回滚（撤条退 mode）或留条但不自称已入缓变，二者不能并存。"""

    def test_rollback_story_extinguishes_bar_and_clears_cell(self, client):
        t = open_ticket(client).json()
        client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        client.post(f"/api/校时单/{t['id']}/失败回滚")
        align = client.get("/api/对读").json()
        cell = next(x for x in align["校时单"] if x["id"] == t["id"])
        assert cell["status"] == "已回滚"
        assert cell["入缓变"] is False
        assert all(not (b["kind"] == "校时单" and b["ref_id"] == t["id"]) for b in align["投影桶"])

    def test_open_inprogress_story_keeps_bar_off_and_flags_unfinished(self, client):
        """完成条先不动（在途）时，页面不能把这单说成已入缓变齐，未完成项得亮着。"""
        t = open_ticket(client).json()
        client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        align = client.get("/api/对读").json()
        cell = next(x for x in align["校时单"] if x["id"] == t["id"])
        assert cell["完成条"] == "熄"
        assert cell["入缓变未完成"] is True
        assert align["对读可称缓变齐"] is False
        # SA-20 不得把这种正常在途状态判成错账
        assert client.get("/api/SA-20").json()["一致"] is True
