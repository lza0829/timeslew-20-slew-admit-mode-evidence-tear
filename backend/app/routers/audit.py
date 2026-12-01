"""审计事件与 SA-20 核对路由。

四个读/写口各自可独立打开：
  GET  /审计事件        审计流水（可按 ticket_id 过滤）
  GET  /拧表速率        缓变单速率行（速率列，步进单不出现）
  GET  /SA-20           mode 列 / 速率行 / 拨表痕 / 对读模式格 四处同号核对
  POST /SA-20/清理错痕/{ticket_id}  清掉与落库 mode 不同轨的残留痕迹
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.db import db
from app.services import audit

router = APIRouter(tags=["审计"])


@router.get("/审计事件")
def get_events(ticket_id: int | None = None):
    with db() as conn:
        return audit.list_events(conn, ticket_id)


@router.get("/拧表速率")
def get_rate_rows(ticket_id: int | None = None):
    with db() as conn:
        return audit.rate_rows(conn, ticket_id)


@router.get("/SA-20")
def sa20():
    with db() as conn:
        return audit.sa20_report(conn)


@router.post("/SA-20/清理错痕/{ticket_id}")
def clean_traces(ticket_id: int):
    with db() as conn:
        try:
            return audit.clean_wrong_traces(conn, ticket_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc))
