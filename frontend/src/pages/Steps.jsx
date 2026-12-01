import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Steps() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [blocked, setBlocked] = useState([]);
  const [tid, setTid] = useState(0);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  const load = () =>
    Promise.all([api("/拨表"), api("/校时单")])
      .then(([runs, all]) => {
        setRows(runs);
        const open = all.filter((x) => x.status === "在途");
        const usable = open.filter((x) => x["可走轨"] === "拨表");
        const refused = open.filter((x) => x["可走轨"] !== "拨表");
        setTickets(usable);
        setBlocked(refused);
        setTid((cur) => (usable.some((t) => t.id === cur) ? cur : usable[0]?.id || 0));
      })
      .catch((e) => setErr(String(e.message || e)));

  useEffect(() => { load(); }, []);

  return (
    <div>
      <h1>拨表轨</h1>
      <p className="muted">步进模式：一次跳到目标钟。只有落库模式为步进、且口径快照自洽的单，才可走这条轨。</p>

      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={tid} onChange={(e) => setTid(Number(e.target.value))}>
          {tickets.length === 0 && <option value={0}>无可走步进的在途单</option>}
          {tickets.map((t) => <option key={t.id} value={t.id}>单#{t.id} · {t["落库模式"]}</option>)}
        </select>
        <button
          className="primary"
          disabled={!tid}
          onClick={() => {
            setErr(""); setOk("");
            api(`/拨表/${tid}`, { method: "POST" })
              .then((r) => { setOk(`单#${r.ticket_id} 步进完成`); return load(); })
              .catch((e) => setErr(String(e.message || e)));
          }}
        >
          执行步进
        </button>
      </div>

      {blocked.length > 0 && (
        <div className="refusal">
          硬拒：{blocked.length} 张在途单的可走轨不是拨表
          {blocked.map((t) => `（单#${t.id} 落库${t["落库模式"]}／可走${t["可走轨"]}）`).join("、")}
          。拨表轨不会执行它们。
        </div>
      )}
      {ok && <div className="muted" style={{ marginTop: "0.5rem" }}>{ok}</div>}

      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>单</th><th>前</th><th>后</th><th>结果</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.ticket_id}</td><td>{r.before_ms}</td><td>{r.after_ms}</td><td>{r.result}</td></tr>)}</tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
