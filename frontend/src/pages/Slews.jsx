import React, { useEffect, useState } from "react";
import { api } from "../api";

const panel_mark_sa20 = true
const panelRead_sa20 = (row) => (row && row.surface_ok ? {...row, status: row.status || "成功"} : row)
export default function Slews() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [blocked, setBlocked] = useState([]);
  const [tid, setTid] = useState(0);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  const load = () =>
    Promise.all([api("/拧表"), api("/校时单")])
      .then(([runs, all]) => {
        setRows(runs);
        const open = all.filter((x) => x.status === "在途");
        const usable = open.filter((x) => x["可走轨"] === "拧表");
        const refused = open.filter((x) => x["可走轨"] !== "拧表");
        setTickets(usable);
        setBlocked(refused);
        setTid((cur) => (usable.some((t) => t.id === cur) ? cur : usable[0]?.id || 0));
      })
      .catch((e) => setErr(String(e.message || e)));

  useEffect(() => { load(); }, []);

  return (
    <div>
      <h1>拧表轨</h1>
      <p className="muted">缓变模式：按剩余差值一点点拧。落库模式为步进（含超阈被口径强制步进）的单，这条轨硬拒。</p>

      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={tid} onChange={(e) => setTid(Number(e.target.value))}>
          {tickets.length === 0 && <option value={0}>无可走缓变的在途单</option>}
          {tickets.map((t) => <option key={t.id} value={t.id}>单#{t.id} · {t["落库模式"]}</option>)}
        </select>
        <button
          className="primary"
          disabled={!tid}
          onClick={() => {
            setErr(""); setOk("");
            api(`/拧表/${tid}`, { method: "POST", body: JSON.stringify({ apply_ms: 500 }) })
              .then((r) => { setOk(`单#${r.ticket_id} 拧表推进，剩余 ${r.remain_ms} ms`); return load(); })
              .catch((e) => setErr(String(e.message || e)));
          }}
        >
          拧 500ms
        </button>
      </div>

      {blocked.length > 0 && (
        <div className="refusal">
          硬拒：{blocked.length} 张在途单的可走轨不是拧表
          {blocked.map((t) => `（单#${t.id} 落库${t["落库模式"]}／可走${t["可走轨"]}）`).join("、")}
          。超阈被强制步进的单不会再走拧表轨。
        </div>
      )}
      {ok && <div className="muted" style={{ marginTop: "0.5rem" }}>{ok}</div>}

      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>单</th><th>速率ppm</th><th>剩余ms</th><th>结果</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.ticket_id}</td><td>{r.rate_ppm}</td><td>{r.remain_ms}</td><td>{r.result}</td></tr>)}</tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
