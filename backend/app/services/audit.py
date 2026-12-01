"""审计与 SA-20 核对。

所有写口在同一事务里落一条 audit_events：成功、拒绝、回滚都留痕，且事件带上当时
落库 mode，保证「入缓变的事件顺序和 mode 对得上同一笔记录」。

SA-20 核对只认真实库内状态：落库 mode、拧表速率行、拨表/拧表痕迹、在途投影四处
必须同号。任何一处对不上都作为 finding 翻出来，不做表面遮盖。
"""
from __future__ import annotations

from app.services.common import now_iso, row_to_dict
from app.services.tickets import TRACK_SLEW, track_for_mode

# 审计事件种类
EV_OPEN = "开单"
EV_STEP = "拨表"
EV_SLEW = "拧表"
EV_CLOSE = "收口"
EV_ROLLBACK = "失败回滚"
EV_RULES = "改钟规"
EV_REFUSE = "拒绝"
EV_CLEAN = "清理错痕"


def record_audit(conn, kind: str, result: str, detail: str,
                 ticket_id=None, device_id=None, mode=None) -> None:
    """在调用方事务内追加一条审计事件；随外层一起提交或回滚。"""
    conn.execute(
        "INSERT INTO audit_events(ticket_id, device_id, mode, kind, result, detail, at)"
        " VALUES (?,?,?,?,?,?,?)",
        (ticket_id, device_id, mode, kind, result, detail, now_iso()),
    )


def record_refusal(detail: str, device_id=None, ticket_id=None, mode=None) -> None:
    """拒绝要留痕，但拒绝本身会让业务事务回滚——所以单独开一个只写审计的事务。

    必须在业务事务已回滚、写锁已释放之后调用（路由层捕获 HTTPException 处）。
    """
    from app.db import db as _db

    with _db() as conn:
        if ticket_id is not None and mode is None:
            t = conn.execute(
                "SELECT mode, device_id FROM sync_tickets WHERE id=?", (ticket_id,)
            ).fetchone()
            if t is not None:
                mode = t["mode"]
                device_id = device_id if device_id is not None else t["device_id"]
        record_audit(
            conn, EV_REFUSE, "拒绝", detail,
            ticket_id=ticket_id, device_id=device_id, mode=mode,
        )


def list_events(conn, ticket_id: int | None = None) -> list[dict]:
    if ticket_id is not None:
        rows = conn.execute(
            "SELECT * FROM audit_events WHERE ticket_id=? ORDER BY id",
            (ticket_id,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT 200").fetchall()
    return [row_to_dict(r) for r in rows]


def rate_rows(conn, ticket_id: int | None = None) -> list[dict]:
    """拧表轨速率行：一张缓变单一行，字段形状固定，可单独打开核对。

    缓变单哪怕一次还没拧，也占一行（拧表次数为 0、速率取钟规当前拧速），
    避免「已入缓变却没有速率行」的空账。步进单不出现在速率行里。
    """
    sql = (
        "SELECT t.id AS ticket_id, t.device_id, t.mode, t.status,"
        "       r.slew_rate_ppm AS rule_rate_ppm,"
        "       COUNT(s.id) AS 拧表次数,"
        "       COALESCE(MAX(s.rate_ppm), r.slew_rate_ppm) AS rate_ppm,"
        "       COALESCE(MIN(s.remain_ms), t.target_ms - d.local_ms) AS remain_ms,"
        "       COALESCE(MAX(s.at), t.opened_at) AS last_at"
        "  FROM sync_tickets t"
        "  JOIN clock_rules r ON r.id = 1"
        "  JOIN devices d ON d.id = t.device_id"
        "  LEFT JOIN slew_runs s ON s.ticket_id = t.id"
        " WHERE t.mode = ?"
    )
    args: list = ["缓变"]
    if ticket_id is not None:
        sql += " AND t.id = ?"
        args.append(ticket_id)
    sql += " GROUP BY t.id ORDER BY t.id DESC"
    out = []
    for row in conn.execute(sql, args).fetchall():
        d = row_to_dict(row)
        d["可走轨"] = TRACK_SLEW
        d["完成"] = int(d["remain_ms"] or 0) == 0 and int(d["拧表次数"] or 0) > 0
        out.append(d)
    return out


def _counts(conn, table: str, ticket_id: int) -> int:
    row = conn.execute(
        f"SELECT COUNT(*) AS c FROM {table} WHERE ticket_id=?", (ticket_id,)
    ).fetchone()
    return int(row["c"])


def annotate_ticket(conn, view: dict) -> dict:
    """给单子读侧投影补完成条与入缓变状态，口径只认真实库态。

    - 完成条：收口、或缓变单已拧到目标（remain=0 且确有拧表痕）才亮；
    - 入缓变：落库缓变且仍在途；
    - 入缓变未完成：缓变在途但还没拧到目标——此项亮着时，任何页面不得自称缓变齐。
    """
    if not view:
        return view
    out = dict(view)
    tid = view.get("id")
    mode = view.get("mode")
    status = view.get("status")
    rate_row = next((r for r in rate_rows(conn, tid)), None)
    slew_n = _counts(conn, "slew_runs", tid)
    step_n = _counts(conn, "step_runs", tid)
    reached = rate_row is not None and int(rate_row.get("remain_ms") or 0) == 0
    complete = status == "已收口" or (mode == "缓变" and reached and slew_n > 0)
    out["速率行"] = rate_row
    out["拨表痕数"] = step_n
    out["拧表痕数"] = slew_n
    out["完成条"] = "亮" if complete else "熄"
    out["入缓变"] = mode == "缓变" and status == "在途"
    out["入缓变完成"] = mode == "缓变" and complete
    out["入缓变未完成"] = mode == "缓变" and status == "在途" and not complete
    out["对读可称缓变齐"] = mode == "缓变" and complete
    return out


def sa20_findings(conn) -> list[dict]:
    """逐单核对 mode 列、速率行、拨表痕、对读投影四处是否同号。"""
    from app.services.tickets import ticket_consistency_error

    findings: list[dict] = []
    tickets = conn.execute("SELECT * FROM sync_tickets ORDER BY id").fetchall()
    for t in tickets:
        d = row_to_dict(t)
        tid = d["id"]
        mode = d["mode"]
        track = track_for_mode(mode)
        step_n = _counts(conn, "step_runs", tid)
        slew_n = _counts(conn, "slew_runs", tid)
        rate_row = next((r for r in rate_rows(conn, tid)), None)
        bucket = conn.execute(
            "SELECT COUNT(*) AS c FROM align_bucket WHERE kind='校时单' AND ref_id=?",
            (tid,),
        ).fetchone()["c"]

        # mode 列与口径快照必须自洽，否则这笔本身就是错账。
        consistency_err = ticket_consistency_error(d)
        if consistency_err:
            findings.append({
                "ticket_id": tid, "面": "mode 列",
                "问题": consistency_err,
            })

        if mode == "步进":
            if slew_n:
                findings.append({
                    "ticket_id": tid, "面": "拧表痕",
                    "问题": f"落库步进却存在 {slew_n} 条拧表痕迹",
                })
            if d["status"] == "在途" and rate_row is not None:
                findings.append({
                    "ticket_id": tid, "面": "速率行",
                    "问题": "步进单在拧表速率行里占了行",
                })
        elif mode == "缓变":
            if step_n:
                findings.append({
                    "ticket_id": tid, "面": "拨表痕",
                    "问题": f"落库缓变却残留 {step_n} 条拨表（跳变）痕迹",
                })
            if d["status"] == "在途" and rate_row is None:
                findings.append({
                    "ticket_id": tid, "面": "速率行",
                    "问题": "缓变在途单没有拧表速率行",
                })

        if d["status"] == "在途" and not bucket:
            findings.append({
                "ticket_id": tid, "面": "对读模式格",
                "问题": "在途单在对读投影桶里没有格子，页面对不上 mode",
            })
        if d["status"] in ("已收口", "已回滚") and bucket:
            findings.append({
                "ticket_id": tid, "面": "对读模式格",
                "问题": f"{d['status']}单仍挂着在途投影格",
            })
    return findings


def unfinished_slew(conn) -> list[dict]:
    """入缓变未完成项：缓变在途但还没拧到目标。

    这是正常在途状态、不是错账，单独列出；它亮着时对读模式格不得自称缓变齐。
    """
    out = []
    for r in rate_rows(conn):
        if r["status"] == "在途" and not r["完成"]:
            out.append({
                "ticket_id": r["ticket_id"],
                "剩余ms": r["remain_ms"],
                "拧表次数": r["拧表次数"],
            })
    return out


def sa20_report(conn) -> dict:
    findings = sa20_findings(conn)
    tickets = [row_to_dict(r) for r in conn.execute(
        "SELECT * FROM sync_tickets ORDER BY id DESC").fetchall()]
    return {
        "tag": "SA-20",
        "一致": not findings,
        "问题数": len(findings),
        "findings": findings,
        "入缓变未完成项": unfinished_slew(conn),
        "速率行": rate_rows(conn),
        "校时单": [
            {
                "ticket_id": t["id"],
                "mode 列": t["mode"],
                "可走轨": track_for_mode(t["mode"]),
                "状态": t["status"],
                "拨表痕数": _counts(conn, "step_runs", t["id"]),
                "拧表痕数": _counts(conn, "slew_runs", t["id"]),
            }
            for t in tickets
        ],
        "事件": list_events(conn),
    }


def clean_wrong_traces(conn, ticket_id: int) -> dict:
    """拨表痕清理口：只删与落库 mode 不同轨的错痕，正确痕迹保留作审计证据。"""
    t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
    if not t:
        raise ValueError("校时单不存在")
    d = row_to_dict(t)
    mode = d["mode"]
    deleted: list[str] = []
    if mode == "缓变":
        cur = conn.execute("DELETE FROM step_runs WHERE ticket_id=?", (ticket_id,))
        if cur.rowcount:
            deleted.append(f"拨表痕 x{cur.rowcount}")
    elif mode == "步进":
        cur = conn.execute("DELETE FROM slew_runs WHERE ticket_id=?", (ticket_id,))
        if cur.rowcount:
            deleted.append(f"拧表痕 x{cur.rowcount}")
    detail = "；".join(deleted) if deleted else "无错痕可清"
    record_audit(
        conn, EV_CLEAN, "完成" if deleted else "无操作", detail,
        ticket_id=ticket_id, device_id=d["device_id"], mode=mode,
    )
    return {"ticket_id": ticket_id, "mode": mode, "清理": deleted, "detail": detail}
