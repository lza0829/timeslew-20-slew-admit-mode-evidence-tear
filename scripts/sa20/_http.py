"""SA-20 核对脚本共用的极简 HTTP 助手（仅标准库，避免对运行环境有额外依赖）。

用法约定：脚本默认打 http://127.0.0.1:12400，可用环境变量 TIMESLEW_BASE 覆盖。
任何断言失败都抛 CheckError，并以非零码退出。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("TIMESLEW_BASE", "http://127.0.0.1:12400").rstrip("/")

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass


def _encode_path(path: str) -> str:
    """对中文路径段做百分号编码，查询串里的保留字符原样保留。"""
    parsed = urllib.parse.urlsplit(path)
    return urllib.parse.urlunsplit((
        parsed.scheme,
        parsed.netloc,
        urllib.parse.quote(parsed.path, safe="/"),
        urllib.parse.quote(parsed.query, safe="=&?%"),
        parsed.fragment,
    ))


class CheckError(AssertionError):
    pass


def request(method: str, path: str, body=None):
    url = f"{BASE}/api{_encode_path(path)}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"detail": raw}
        return exc.code, payload


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise CheckError(msg)


def run(main) -> None:
    try:
        main()
    except CheckError as exc:
        print(f"[FAIL] {exc}")
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {type(exc).__name__}: {exc}")
        sys.exit(2)
    print("[PASS]")
    sys.exit(0)


def set_policy(policy: str, threshold: int | None = None):
    body = {"over_threshold_policy": policy}
    if threshold is not None:
        body["step_threshold_ms"] = threshold
    code, payload = request("PATCH", "/钟规", body)
    check(code == 200, f"设置钟规失败: {code} {payload}")
    return payload


def open_ticket(device_id: int = 1, source_id: int = 1, mode: str = "缓变"):
    return request("POST", "/校时单", {"device_id": device_id, "source_id": source_id, "mode": mode})


def rollback(ticket_id: int):
    return request("POST", f"/校时单/{ticket_id}/失败回滚")
