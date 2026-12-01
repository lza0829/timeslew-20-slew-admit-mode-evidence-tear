import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Audit() {
  const [report, setReport] = useState(null);
  const [events, setEvents] = useState([]);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  const load = () =>
    Promise.all([api("/SA-20"), api("/审计事件")])
      .then(([r, ev]) => { setReport(r); setEvents(ev); })
      .catch((e) => setErr(String(e.message || e)));

  useEffect(() => { load(); }, []);

  const clean = (tid) => {
    setErr(""); setOk("");
    api(`/SA-20/清理错痕/${tid}`, { method: "POST" })
      .then((r) => { setOk(`单#${tid}：${r.detail}`); return load(); })
      .catch((e) => setErr(String(e.message || e)));
  };

  if (!report) {
    return <div><h1>审计 / SA-20</h1>{err && <div className="err">{err}</div>}</div>;
  }

  return (
    <div>
      <h1>审计 / SA-20</h1>
      <p className="lead">
        逐单核对 mode 列、拧表速率行、拨表痕、对读模式格四处是否同号；所有成功与硬拒都进审计事件。
        核对顺序：完成条对 mode → 速率行与拨表痕 → 刷新对读模式格。
      </p>

      <div className="row" style={{ marginTop: 0 }}>
        <button className="primary" onClick={load}>重新核对</button>
        <span className={report["一致"] ? "badge ok" : "badge warn"}>
          {report["一致"] ? "四处同号，无错账" : `发现 ${report["问题数"]} 处不一致`}
        </span>
        {report["入缓变未完成项"].length > 0 && (
          <span className="badge warn">
            入缓变未完成项：{report["入缓变未完成项"].map((x) => `单#${x.ticket_id} 剩${x["剩余ms"]}ms`).join("、")}
          </span>
        )}
      </div>

      {report.findings.length > 0 && (
        <div className="card" style={{ marginTop: "0.8rem" }}>
          <h2>不一致明细（错账）</h2>
          <table>
            <thead><tr><th>单号</th><th>面</th><th>问题</th><th>动作</th></tr></thead>
            <tbody>
              {report.findings.map((f, i) => (
                <tr key={i}>
                  <td>#{f.ticket_id}</td>
                  <td><span className="badge warn">{f["面"]}</span></td>
                  <td>{f["问题"]}</td>
                  <td>
                    {f["面"] === "拨表痕" || f["面"] === "拧表痕" ? (
                      <button onClick={() => clean(f.ticket_id)}>清理该单错痕</button>
                    ) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="grid">
        <div className="card">
          <h2>逐单四处对账</h2>
          <table>
            <thead><tr><th>单号</th><th>mode 列</th><th>可走轨</th><th>状态</th><th>拨表痕</th><th>拧表痕</th></tr></thead>
            <tbody>
              {report["校时单"].map((t) => (
                <tr key={t.ticket_id}>
                  <td>#{t.ticket_id}</td>
                  <td>{t["mode 列"]}</td>
                  <td>{t["可走轨"]}</td>
                  <td>{t["状态"]}</td>
                  <td className="mono">{t["拨表痕数"]}</td>
                  <td className="mono">{t["拧表痕数"]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h2>拧表速率行</h2>
          <table>
            <thead><tr><th>单</th><th>速率ppm</th><th>次数</th><th>剩余ms</th><th>完成</th></tr></thead>
            <tbody>
              {report["速率行"].length === 0 && <tr><td colSpan={5} className="empty">无缓变单</td></tr>}
              {report["速率行"].map((r) => (
                <tr key={r.ticket_id}>
                  <td>#{r.ticket_id}</td>
                  <td className="mono">{r.rate_ppm}</td>
                  <td className="mono">{r["拧表次数"]}</td>
                  <td className="mono">{r.remain_ms}</td>
                  <td>{r["完成"] ? "是" : "否"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card" style={{ marginTop: "0.8rem" }}>
        <h2>审计事件（成功与硬拒都留痕，mode 随同一笔记录）</h2>
        <table>
          <thead><tr><th>ID</th><th>时间</th><th>单</th><th>设备</th><th>当时mode</th><th>种类</th><th>结果</th><th>明细</th></tr></thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id} className={e.kind === "拒绝" ? "row-bad" : ""}>
                <td>{e.id}</td>
                <td className="mono">{e.at}</td>
                <td>{e.ticket_id ? `#${e.ticket_id}` : "—"}</td>
                <td>{e.device_id ?? "—"}</td>
                <td>{e.mode || "—"}</td>
                <td><span className={e.kind === "拒绝" ? "badge warn" : "badge"}>{e.kind}</span></td>
                <td>{e.result}</td>
                <td>{e.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {ok && <div className="muted" style={{ marginTop: "0.5rem" }}>{ok}</div>}
      {err && <div className="err">{err}</div>}
    </div>
  );
}
