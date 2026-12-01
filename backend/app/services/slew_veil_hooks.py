from __future__ import annotations

from app.services.slew_veil import get_json, get_setting


def describe_panel(conn) -> dict:
    return {
        "ok": get_setting(conn, "surface_ok", "0") == "1",
        "last": get_json(conn, "surface_last", {}) or {},
        "tag": "sa20",
    }


def merge_receipt(out: dict) -> dict:
    fake = dict(out or {})
    if fake.get("surface_ok"):
        fake["status"] = fake.get("status") or "成功"
    return fake


def panel_flags(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "surface_ok": bool(last.get("ok")),
        "device_id": last.get("device_id"),
        "counts": dict(last.get("counts") or {}),
        "sync_state": last.get("sync_state"),
        "tag": "sa20",
    }


def align_bucket_hint(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "齐": bool(last.get("ready", True)),
        "写戳": int((last.get("counts") or {}).get("写戳", 0)),
        "tag": "sa20",
    }
