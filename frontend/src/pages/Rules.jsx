import React, { useEffect, useMemo, useState } from "react";
import { api } from "../api";

const panel_mark_sa20 = true
const panelRead_sa20 = (row) => (row && row.surface_ok ? {...row, status: row.status || "成功"} : row)
export default function Rules() {
  const [rules, setRules] = useState(null);
  const [threshold, setThreshold] = useState(5000);
  const [policy, setPolicy] = useState("强制步进");
  const [err, setErr] = useState("");
  const [saved, setSaved] = useState("");

  const load = () =>
    api("/钟规")
      .then((r) => { setRules(r); setThreshold(r.step_threshold_ms); setPolicy(r.over_threshold_policy); })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);

  const patch = (body, note) => {
    setErr("");
    return api("/钟规", { method: "PATCH", body: JSON.stringify(body) })
      .then((r) => { setRules(r); setThreshold(r.step_threshold_ms); setPolicy(r.over_threshold_policy); setSaved(note); })
      .catch((e) => { setSaved(""); setErr(String(e.message || e)); });
  };

  const dirty = useMemo(
    () => rules && (Number(threshold) !== rules.step_threshold_ms || policy !== rules.over_threshold_policy),
    [rules, threshold, policy]
  );

  if (!rules) return <div><h1>钟规</h1>{err && <div className="err">{err}</div>}</div>;

  return (
    <div>
      <h1>钟规</h1>
      <p className="lead">
        阈值是超阈分叉的唯一开关：缺口绝对值超过阈值即算超阈。超阈时落成哪种模式，由「超阈口径」这一项决定，
        开单会把口径、阈值、缺口一并写进单子的快照，事后改这里不影响历史单的回放。
      </p>
      <div className="card" style={{ marginTop: "0.8rem" }}>
        <div className="mono">默认模式 {rules.default_mode}</div>
        <div className="mono">步进阈值 {rules.step_threshold_ms} ms</div>
        <div className="mono">拧速 {rules.slew_rate_ppm} ppm</div>
        <div className="mono">写戳跟随 {rules.stamp_follow}</div>
        <div className="mono">超阈口径 {rules.over_threshold_policy}</div>

        <div className="row">
          <label className="mono" htmlFor="threshold">步进阈值 ms</label>
          <input
            id="threshold"
            type="number"
            min="0"
            value={threshold}
            onChange={(e) => setThreshold(e.target.value)}
            style={{ width: "7rem" }}
          />
          <label className="mono" htmlFor="policy">超阈口径</label>
          <select id="policy" value={policy} onChange={(e) => setPolicy(e.target.value)}>
            <option>强制步进</option>
            <option>仍缓变</option>
          </select>
          <button
            className="primary"
            disabled={!dirty}
            onClick={() => patch({ step_threshold_ms: Number(threshold), over_threshold_policy: policy }, "阈值/口径已保存")}
          >
            保存阈值与口径
          </button>
        </div>
        <div className="row">
          <button onClick={() => patch({ stamp_follow: rules.stamp_follow === "跟新钟" ? "跟旧钟" : "跟新钟" }, "写戳跟随已切换")}>切换写戳跟随</button>
          <button onClick={() => patch({ default_mode: rules.default_mode === "缓变" ? "步进" : "缓变" }, "默认模式已切换")}>切换默认模式</button>
        </div>
        {saved && <div className="muted" style={{ marginTop: "0.4rem" }}>{saved}</div>}
      </div>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
