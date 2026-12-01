"""SA-20：入缓变后 mode 列、拧表速率行、拨表痕、对读模式格四处必须同号。

核对顺序固定：先拿完成条对 mode，接着看速率行和拨表痕，最后刷新对读模式格。
每个面都能单独打开核对；拨表痕残留不得拿来顶替 mode 的验收。
"""
from __future__ import annotations

import pytest


def set_policy(c, policy: str, threshold: int | None = None):
    body = {"over_threshold_policy": policy}
    if threshold is not None:
        body["step_threshold_ms"] = threshold
    assert c.patch("/api/钟规", json=body).status_code == 200


def open_ticket(c, device_id=1, source_id=1, mode="缓变"):
    return c.post("/api/校时单", json={"device_id": device_id, "source_id": source_id, "mode": mode})


def order_of_checks(c, tid: int) -> dict:
    """按规定顺序走一遍核对，返回每一步的真实读数。"""
    # 1) 完成条对 mode
    ticket = c.get(f"/api/校时单/{tid}").json()
    # 2) 速率行与拨表痕
    rate = c.get(f"/api/拧表速率", params={"ticket_id": tid}).json()
    step_n = c.get("/api/SA-20").json()
    # 3) 刷新对读模式格
    align = c.get("/api/对读").json()
    cell = next(x for x in align["校时单"] if x["id"] == tid)
    return {"ticket": ticket, "rate": rate, "sa20": step_n, "align": align, "cell": cell}


class TestOpenWritePort:
    """开单写口单独测。"""

    def test_open_slew_persists_slew_mode(self, client):
        t = open_ticket(client).json()
        assert t["落库模式"] == "缓变"
        assert t["status"] == "在途"
        assert t["可走轨"] == "拧表"
        # 审计里这一笔事件顺序与 mode 对得上同一记录
        ev = client.get(f"/api/审计事件?ticket_id={t['id']}").json()
        assert ev[0]["kind"] == "开单" and ev[0]["result"] == "入缓变" and ev[0]["mode"] == "缓变"

    def test_open_event_carries_mode_snapshot(self, client):
        set_policy(client, "强制步进", threshold=3000)
        t = open_ticket(client).json()
        ev = client.get(f"/api/审计事件?ticket_id={t['id']}").json()
        assert t["落库模式"] == "步进"
        assert ev[0]["mode"] == "步进" and ev[0]["result"] == "入步进"


class TestModeColumn:
    """mode 列单独测：只认真实库内 mode，徽标颜色不算数。"""

    def test_mode_column_is_source_of_truth(self, client):
        t = open_ticket(client).json()
        listed = next(x for x in client.get("/api/校时单").json() if x["id"] == t["id"])
        assert listed["落库模式"] == "缓变"
        probe = client.get(f"/api/校时单/{t['id']}/可走轨").json()
        assert probe["落库模式"] == "缓变" and probe["可走轨"] == "拧表"
        assert probe["拨轨可用"] is False and probe["拧轨可用"] is True

    def test_manual_mode_tamper_is_flagged_as_wrong_account(self, client):
        from app.db import db

        t = open_ticket(client).json()
        with db() as conn:
            conn.execute("UPDATE sync_tickets SET mode='步进' WHERE id=?", (t["id"],))
        view = client.get(f"/api/校时单/{t['id']}").json()
        assert view["口径一致"] is False and view["错账"]
        report = client.get("/api/SA-20").json()
        assert any(f["ticket_id"] == t["id"] for f in report["findings"])


class TestRateRow:
    """拧表轨速率行单独测：缓变单必须有速率行，步进单不得出现。"""

    def test_slew_ticket_has_rate_row_even_before_first_push(self, client):
        t = open_ticket(client).json()
        rows = client.get("/api/拧表速率").json()
        mine = [r for r in rows if r["ticket_id"] == t["id"]]
        assert len(mine) == 1
        assert mine[0]["mode"] == "缓变" and mine[0]["可走轨"] == "拧表"
        assert mine[0]["rate_ppm"] > 0 and mine[0]["拧表次数"] == 0

    def test_rate_row_absent_for_step_ticket(self, client):
        set_policy(client, "强制步进", threshold=3000)
        t = open_ticket(client).json()
        assert t["落库模式"] == "步进"
        assert client.get("/api/拧表速率", params={"ticket_id": t["id"]}).json() == []

    def test_rate_row_updates_after_push(self, client):
        t = open_ticket(client).json()
        client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        row = client.get("/api/拧表速率", params={"ticket_id": t["id"]}).json()[0]
        assert row["拧表次数"] == 1 and row["remain_ms"] == 2700 and row["完成"] is False


class TestStepTraceCleanup:
    """拨表痕清理单独测：错痕要能被 SA-20 翻出并清掉，正确痕迹保留。"""

    def test_step_trace_on_slew_ticket_is_findable_and_cleanable(self, client):
        from app.db import db

        t = open_ticket(client).json()
        with db() as conn:
            conn.execute(
                "INSERT INTO step_runs(ticket_id,before_ms,after_ms,at,result) VALUES (?,?,?,?,?)",
                (t["id"], 1, 2, "x", "步进完成"),
            )
        report = client.get("/api/SA-20").json()
        hit = [f for f in report["findings"] if f["ticket_id"] == t["id"] and f["面"] == "拨表痕"]
        assert hit and "拨表" in hit[0]["问题"]

        cleaned = client.post(f"/api/SA-20/清理错痕/{t['id']}").json()
        assert cleaned["清理"] == ["拨表痕 x1"]
        assert client.get("/api/SA-20").json()["一致"] is True
        last = client.get(f"/api/审计事件?ticket_id={t['id']}").json()[-1]
        assert last["kind"] == "清理错痕"

    def test_step_trace_cannot_substitute_mode_acceptance(self, client):
        """拨表痕还留着也不能拿它顶替 mode 的验收：mode 仍须与口径快照一致。"""
        from app.db import db

        t = open_ticket(client).json()
        with db() as conn:
            conn.execute(
                "INSERT INTO step_runs(ticket_id,before_ms,after_ms,at,result) VALUES (?,?,?,?,?)",
                (t["id"], 1, 2, "x", "步进完成"),
            )
        # 有拨表痕不等于这单是步进：可走轨探针仍只认真实 mode
        probe = client.get(f"/api/校时单/{t['id']}/可走轨").json()
        assert probe["落库模式"] == "缓变" and probe["拨轨可用"] is False
        # 拨表执行口照样硬拒
        assert client.post(f"/api/拨表/{t['id']}").status_code == 409


class TestAlignModeCell:
    """对读模式格单独测。"""

    def test_align_cell_matches_mode_and_track(self, client):
        t = open_ticket(client).json()
        cell = next(x for x in client.get("/api/对读").json()["校时单"] if x["id"] == t["id"])
        assert cell["落库模式"] == "缓变" and cell["可走轨"] == "拧表"

    def test_unfinished_slew_cell_must_not_claim_aligned(self, client):
        """未完成项还没结时，对读模式格不能自称已经缓变齐。"""
        t = open_ticket(client).json()
        client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        align = client.get("/api/对读").json()
        cell = next(x for x in align["校时单"] if x["id"] == t["id"])
        assert cell["入缓变未完成"] is True
        assert cell["对读可称缓变齐"] is False
        assert align["对读可称缓变齐"] is False
        assert t["id"] in align["入缓变未完成项"]

    def test_finished_slew_cell_may_claim_aligned(self, client):
        t = open_ticket(client).json()
        # 3200 缺口，每次 500，拧到归零
        for _ in range(7):
            client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        align = client.get("/api/对读").json()
        cell = next(x for x in align["校时单"] if x["id"] == t["id"])
        assert cell["入缓变未完成"] is False and cell["对读可称缓变齐"] is True
        assert align["对读可称缓变齐"] is True


class TestThresholdSideRead:
    """钟规阈值旁读单独测：阈值/口径在对读与钟规口读得到，且不被篡改。"""

    def test_threshold_visible_on_rules_and_align(self, client):
        set_policy(client, "仍缓变", threshold=2000)
        rules = client.get("/api/钟规").json()
        assert rules["step_threshold_ms"] == 2000 and rules["over_threshold_policy"] == "仍缓变"
        align = client.get("/api/对读").json()
        assert align["钟规"]["step_threshold_ms"] == 2000
        matrix = align["缺口对照"][0]
        assert matrix["超阈"] is True and matrix["仍缓变口径落库"] == "缓变"


class TestAuditTrail:
    """审计事件单独测。"""

    def test_refusal_leaves_reviewable_trace(self, client):
        t = open_ticket(client).json()
        # 缓变单误点拨表（跳变）：硬拒 + 留痕
        r = client.post(f"/api/拨表/{t['id']}")
        assert r.status_code == 409
        ev = client.get(f"/api/审计事件?ticket_id={t['id']}").json()
        refusals = [e for e in ev if e["kind"] == "拒绝"]
        assert refusals and refusals[0]["mode"] == "缓变"

    def test_step_ticket_slew_button_refused_and_traced(self, client):
        """步进单上误点入缓变/拧表要拒绝，并留下能回看的痕迹。"""
        set_policy(client, "强制步进", threshold=3000)
        t = open_ticket(client).json()
        assert t["落库模式"] == "步进"
        r = client.post(f"/api/拧表/{t['id']}", json={"apply_ms": 500})
        assert r.status_code == 409
        refusals = [e for e in client.get(f"/api/审计事件?ticket_id={t['id']}").json()
                    if e["kind"] == "拒绝"]
        assert refusals

    def test_duplicate_open_refused_and_traced(self, client):
        open_ticket(client)
        r = open_ticket(client)
        assert r.status_code == 409
        refusals = [e for e in client.get("/api/审计事件").json() if e["kind"] == "拒绝"]
        assert any("在途校时单" in e["detail"] for e in refusals)


class TestOrderedCheck:
    def test_full_ordered_check_flow(self, client):
        """完整走一遍：完成条→mode→速率行→拨表痕→刷新对读模式格。"""
        t = open_ticket(client).json()
        seen = order_of_checks(client, t["id"])
        assert seen["ticket"]["完成条"] == "熄"
        assert seen["ticket"]["落库模式"] == "缓变"
        assert seen["rate"] and seen["rate"][0]["可走轨"] == "拧表"
        assert seen["cell"]["落库模式"] == "缓变"
        assert seen["sa20"]["一致"] is True
