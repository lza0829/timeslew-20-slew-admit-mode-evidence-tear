from __future__ import annotations

import threading

import pytest


def set_policy(c, policy: str, threshold: int | None = None):
    body = {"over_threshold_policy": policy}
    if threshold is not None:
        body["step_threshold_ms"] = threshold
    r = c.patch("/api/钟规", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def open_ticket(c, device_id=1, source_id=1, mode="缓变"):
    return c.post("/api/校时单", json={"device_id": device_id, "source_id": source_id, "mode": mode})


# 夹具基线：设备1 本地慢 3200ms（<5000 阈值）。把阈值压到 3000ms 即「缺口超阈」。
def make_over_threshold(c, policy):
    set_policy(c, policy, threshold=3000)


def assert_single_mode_and_track(ticket):
    """业务硬约束：一张单只有一个落库 mode，且可走轨唯一。"""
    mode = ticket["落库模式"]
    assert mode in ("步进", "缓变")
    expected = "拨表" if mode == "步进" else "拧表"
    assert ticket["可走轨"] == expected
    assert ticket["拨轨可用"] is (mode == "步进")
    assert ticket["拧轨可用"] is (mode == "缓变")
    assert bool(ticket["拨轨可用"]) ^ bool(ticket["拧轨可用"])


class TestForceStepPolicy:
    """口径=强制步进：超阈请求缓变也必须落成步进，且不得再走拧表轨。"""

    def test_over_threshold_slew_request_persists_as_step(self, client):
        make_over_threshold(client, "强制步进")
        r = open_ticket(client, mode="缓变")
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["超阈"] is True
        assert t["请求模式"] == "缓变"
        assert t["落库模式"] == "步进"
        assert t["是否改模"] is True
        assert_single_mode_and_track(t)

    def test_forced_step_cannot_touch_slew_track(self, client):
        make_over_threshold(client, "强制步进")
        t = open_ticket(client, mode="缓变").json()
        assert client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500}).status_code == 409
        # 拧表被拒后，设备钟一步没动，单仍只在拨表轨上可走。
        dev = client.get(f"/api/设备/{t['device_id']}").json()
        assert dev["local_ms"] == t["target_ms"] - t["缺口ms"]
        probe = client.get(f"/api/校时单/{t['id']}/可走轨").json()
        assert probe["可走轨"] == "拨表"

    def test_forced_step_track_executes(self, client):
        make_over_threshold(client, "强制步进")
        t = open_ticket(client, mode="缓变").json()
        r = client.post(f"/api/拨表/{t['id']}")
        assert r.status_code == 200, r.text
        assert r.json()["result"] == "步进完成"

    def test_slew_ui_cell_not_left_showing_slew(self, client):
        """对读模式格不得仍显示缓变：落库/回执/对读三处必须同为步进。"""
        make_over_threshold(client, "强制步进")
        t = open_ticket(client, mode="缓变").json()
        row = next(x for x in client.get("/api/校时单").json() if x["id"] == t["id"])
        assert row["落库模式"] == "步进"
        assert row["请求模式"] == "缓变"
        align = client.get("/api/对读").json()
        at = next(x for x in align["校时单"] if x["id"] == t["id"])
        assert at["落库模式"] == "步进"
        assert at["可走轨"] == "拨表"
        assert at["拧轨可用"] is False


    def test_over_threshold_step_request_contrast(self, client):
        """超阈请求步进对照：强制步进口径下请求步进也落步进、走拨表轨。"""
        make_over_threshold(client, "强制步进")
        t = open_ticket(client, mode="步进").json()
        assert t["超阈"] is True
        assert t["请求模式"] == "步进"
        assert t["落库模式"] == "步进"
        assert t["是否改模"] is False
        assert t["可走轨"] == "拨表"
        assert client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500}).status_code == 409


class TestKeepSlewPolicy:
    """口径=仍缓变：超阈请求缓变必须仍落成缓变，不得偷偷改成步进。"""

    def test_over_threshold_slew_request_stays_slew(self, client):
        make_over_threshold(client, "仍缓变")
        r = open_ticket(client, mode="缓变")
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["超阈"] is True
        assert t["落库模式"] == "缓变"
        assert t["是否改模"] is False
        assert_single_mode_and_track(t)

    def test_keep_slew_cannot_use_step_track(self, client):
        make_over_threshold(client, "仍缓变")
        t = open_ticket(client, mode="缓变").json()
        # 「缓变口径下拨表入口是否拒」——必须拒。
        assert client.post(f"/api/拨表/{t['id']}").status_code == 409
        assert client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500}).status_code == 200

    def test_over_threshold_step_request_contrast(self, client):
        """超阈请求步进对照：仍缓变口径下请求步进，就落步进、走拨表轨。"""
        make_over_threshold(client, "仍缓变")
        t = open_ticket(client, mode="步进").json()
        assert t["超阈"] is True
        assert t["落库模式"] == "步进"
        assert t["可走轨"] == "拨表"
        assert client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500}).status_code == 409


class TestReplay:
    def test_replay_is_snapshot_not_current_rule(self, client):
        make_over_threshold(client, "强制步进")
        t = open_ticket(client, mode="缓变").json()
        # 事后把阈值与口径都改掉，历史单的结论不得被改写。
        set_policy(client, "仍缓变", threshold=10_000)
        replay = client.get(f"/api/校时单/{t['id']}/口径回放").json()
        assert replay["可重放"] is True
        assert replay["重放一致"] is True
        assert replay["重算落库模式"] == "步进"
        assert replay["可走轨"] == "拨表"

    def test_both_policies_replay_separately(self, client):
        make_over_threshold(client, "强制步进")
        forced = open_ticket(client, mode="缓变").json()
        client.post(f"/api/校时单/{forced['id']}/失败回滚")
        set_policy(client, "仍缓变", threshold=3000)
        kept = open_ticket(client, mode="缓变").json()

        rf = client.get(f"/api/校时单/{forced['id']}/口径回放").json()
        rk = client.get(f"/api/校时单/{kept['id']}/口径回放").json()
        assert rf["重算落库模式"] == "步进" and rk["重算落库模式"] == "缓变"
        assert rf["可走轨"] == "拨表" and rk["可走轨"] == "拧表"
        # 两侧结论必须能分开验。
        assert rf["重放一致"] and rk["重放一致"]


class TestThresholdEditInterleaving:
    def test_concurrent_opens_with_threshold_edit_jump_together(self, client):
        """改阈值瞬间连开两张缓变单：mode 与可走轨必须同跳，不得一单一模。"""
        set_policy(client, "强制步进", threshold=3000)
        results = []
        barrier = threading.Barrier(2)

        def opener():
            barrier.wait()
            r = open_ticket(client, mode="缓变")
            results.append((r.status_code, r.json()))

        threads = [threading.Thread(target=opener) for _ in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        # 同一设备只允许一张在途单，另一张必须被挡在开单前，不得落半截。
        codes = sorted(code for code, _ in results)
        assert codes[0] == 200 and 409 in codes
        ok = next(body for code, body in results if code == 200)
        assert ok["落库模式"] == "步进"
        assert ok["可走轨"] == "拨表"
        open_rows = [x for x in client.get("/api/校时单").json() if x["status"] == "在途"]
        assert len(open_rows) == 1

    def test_threshold_edit_between_opens_takes_effect_atomically(self, client):
        set_policy(client, "强制步进", threshold=3000)
        first = open_ticket(client, mode="缓变", device_id=1).json()
        assert first["落库模式"] == "步进"
        client.post(f"/api/校时单/{first['id']}/失败回滚")

        set_policy(client, "强制步进", threshold=4000)
        second = open_ticket(client, mode="缓变", device_id=1).json()
        # 3200 < 4000，这张不再超阈，必须回到缓变、只走拧表轨。
        assert second["阈值ms"] == 4000
        assert second["超阈"] is False
        assert second["落库模式"] == "缓变"
        assert second["可走轨"] == "拧表"
        assert client.post(f"/api/拨表/{second['id']}").status_code == 409


class TestHalfwayFailure:
    def test_open_failure_rolls_back_everything(self, client, monkeypatch):
        make_over_threshold(client, "强制步进")
        before_dev = client.get("/api/设备/1").json()
        before_bucket = client.get("/api/对读").json()["投影桶"]
        before_tickets = client.get("/api/校时单").json()

        from app.routers import syncs

        def boom(_row):
            raise RuntimeError("回执组装失败")

        monkeypatch.setattr(syncs, "ticket_detail", boom)
        with pytest.raises(RuntimeError):
            open_ticket(client, mode="缓变")

        # 事务整体回滚：单没落、设备状态没变、对读没留下在途格子。
        assert client.get("/api/校时单").json() == before_tickets
        after_dev = client.get("/api/设备/1").json()
        assert after_dev["sync_state"] == before_dev["sync_state"]
        assert after_dev["local_ms"] == before_dev["local_ms"]
        assert "在途" not in str(client.get("/api/对读").json()["投影桶"])
        assert len(client.get("/api/对读").json()["投影桶"]) >= len(before_bucket)

    def test_rollback_clears_track_and_reenables_open(self, client):
        make_over_threshold(client, "强制步进")
        t = open_ticket(client, mode="缓变").json()
        assert client.post(f"/api/校时单/{t['id']}/失败回滚").status_code == 200
        # 回滚后在途格被清，设备可再次开单。
        assert "在途" not in str(client.get("/api/对读").json()["投影桶"])
        t2 = open_ticket(client, mode="缓变").json()
        assert t2["id"] != t["id"]
        assert t2["落库模式"] == "步进"


class TestSingleModeInvariant:
    def test_preflight_matches_committed_ticket(self, client):
        make_over_threshold(client, "强制步进")
        pre = client.get("/api/开单预检", params={"device_id": 1, "source_id": 1, "mode": "缓变"}).json()
        t = open_ticket(client, mode="缓变").json()
        assert pre["落库模式"] == t["落库模式"] == "步进"
        assert pre["可走轨"] == t["可走轨"] == "拨表"

    def test_inconsistent_snapshot_blocks_both_tracks(self, client):
        """混用即错账：口径快照与落库 mode 打架时，两条轨都硬拒。"""
        make_over_threshold(client, "强制步进")
        t = open_ticket(client, mode="缓变").json()
        # 直接把库里的 mode 篡改成缓变，制造「有人落成缓变」的错账。
        from app.db import db

        with db() as conn:
            conn.execute("UPDATE sync_tickets SET mode='缓变' WHERE id=?", (t["id"],))

        assert client.post(f"/api/拨表/{t['id']}").status_code == 409
        assert client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500}).status_code == 409
        view = client.get(f"/api/校时单/{t['id']}").json()
        assert view["口径一致"] is False
        assert view["错账"]
