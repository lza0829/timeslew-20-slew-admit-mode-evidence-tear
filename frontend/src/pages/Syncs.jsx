import React, { useEffect, useMemo, useState } from "react";
import { api } from "../api";

function modeBadge(mode) {
  if (mode === "步进") return "badge step";
  if (mode === "缓变") return "badge slew";
  return "badge";
}

function trackBadge(track) {
  if (track === "拨表") return "badge step";
  if (track === "拧表") return "badge slew";
  return "badge";
}

export default function Syncs() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [sources, setSources] = useState([]);
  const [rules, setRules] = useState(null);
  const [deviceId, setDeviceId] = useState(1);
  const [sourceId, setSourceId] = useState(1);
  const [mode, setMode] = useState("缓变");
  const [preview, setPreview] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [replays, setReplays] = useState({});
  const [detail, setDetail] = useState(null);
  const [probe, setProbe] = useState(null);
  const [err, setErr] = useState("");

  const load = () =>
    Promise.all([api("/校时单"), api("/设备"), api("/源钟"), api("/钟规")])
      .then(([tickets, devs, srcs, r]) => {
        setRows(tickets);
        setDevices(devs);
        setSources(srcs);
        setRules(r);
        if (devs[0]) setDeviceId((cur) => (devs.some((d) => d.id === cur) ? cur : devs[0].id));
        if (srcs[0]) setSourceId((cur) => (srcs.some((s) => s.id === cur) ? cur : srcs[0].id));
      })
      .catch((e) => setErr(String(e.message || e)));

  useEffect(() => { load(); }, []);

  // 开单前探针：与开单同一套缺口度量与口径解析，只是不落库。
  useEffect(() => {
    if (!deviceId || !sourceId) return;
    let alive = true;
    api(`/开单预检?device_id=${deviceId}&source_id=${sourceId}&mode=${encodeURIComponent(mode)}`)
      .then((p) => { if (alive) setPreview(p); })
      .catch((e) => { if (alive) { setPreview(null); setErr(String(e.message || e)); } });
    return () => { alive = false; };
  }, [deviceId, sourceId, mode, rules]);

  const openTicket = () => {
    setErr("");
    api("/校时单", {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId, source_id: sourceId, mode }),
    })
      .then((t) => { setReceipt(t); return load(); })
      .catch((e) => { setReceipt(null); setErr(String(e.message || e)); });
  };

  const replay = (id) => {
    api(`/校时单/${id}/口径回放`)
      .then((r) => setReplays((cur) => ({ ...cur, [id]: r })))
      .catch((e) => setErr(String(e.message || e)));
  };

  const inspect = (id) => {
    Promise.all([api(`/校时单/${id}`), api(`/校时单/${id}/可走轨`)])
      .then(([d, p]) => { setDetail(d); setProbe(p); })
      .catch((e) => setErr(String(e.message || e)));
  };

  const openCount = useMemo(() => rows.filter((t) => t.status === "在途").length, [rows]);

  return (
    <div>
      <h1>校时单</h1>
      <p className="lead">
        开单先度量「设备钟册 × 源钟旁读」的缺口，再对照钟规阈值。超阈时落成哪种模式由钟规口径决定；
        落库模式只允许一个，可走轨随落库模式唯一确定。
      </p>

      {rules && (
        <div className="card" style={{ marginBottom: "0.8rem" }}>
          <div className="row" style={{ marginTop: 0 }}>
            <span className="badge">阈值 {rules.step_threshold_ms} ms</span>
            <span className="badge">超阈口径 {rules.over_threshold_policy}</span>
            <span className="badge">默认模式 {rules.default_mode}</span>
            <span className="muted">在途单 {openCount}</span>
          </div>
        </div>
      )}

      <div className="card">
        <div className="row" style={{ marginTop: 0 }}>
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>
            {devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          <select value={sourceId} onChange={(e) => setSourceId(Number(e.target.value))}>
            {sources.map((s) => <option key={s.id} value={s.id}>{s.name}{s.reachable ? "" : "（不可达）"}</option>)}
          </select>
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            <option>缓变</option>
            <option>步进</option>
          </select>
          <button className="primary" onClick={openTicket}>开校时单</button>
        </div>

        {preview && (
          <div className="preflight">
            <div className="metric-label">开单预检（未落库）</div>
            <div className="row" style={{ marginTop: "0.35rem" }}>
              <span className="badge">缺口 {preview["缺口ms"]} ms</span>
              <span className={preview["超阈"] ? "badge warn" : "badge ok"}>
                {preview["超阈"] ? "缺口超阈" : "缺口未超阈"}
              </span>
              <span className="badge">阈值 {preview["阈值ms"]} ms</span>
              <span className="badge">口径 {preview["口径"]}</span>
              <span className={modeBadge(preview["落库模式"])}>落库 {preview["落库模式"]}</span>
              <span className={trackBadge(preview["可走轨"])}>可走 {preview["可走轨"]}</span>
              {preview["是否改模"] && <span className="badge warn">请求 {preview["请求模式"]} 将被改模</span>}
            </div>
            <div className="muted" style={{ marginTop: "0.3rem" }}>{preview["说明"]}</div>
          </div>
        )}
      </div>

      {receipt && (
        <div className="card receipt" style={{ marginTop: "0.8rem" }}>
          <div className="metric-label">开单回执 · 单 #{receipt.id}</div>
          <div className="row" style={{ marginTop: "0.35rem" }}>
            <span className="badge">请求 {receipt["请求模式"]}</span>
            <span className={modeBadge(receipt["落库模式"])}>落库 {receipt["落库模式"]}</span>
            <span className="badge">缺口 {receipt["缺口ms"]} ms / 阈值 {receipt["阈值ms"]} ms</span>
            <span className={receipt["超阈"] ? "badge warn" : "badge ok"}>{receipt["超阈"] ? "超阈" : "未超阈"}</span>
            <span className="badge">口径 {receipt["口径"]}</span>
            <span className={trackBadge(receipt["可走轨"])}>可走 {receipt["可走轨"]}</span>
            <span className={receipt["拨轨可用"] ? "badge ok" : "badge"} >拨轨{receipt["拨轨可用"] ? "可用" : "禁用"}</span>
            <span className={receipt["拧轨可用"] ? "badge ok" : "badge"}>拧轨{receipt["拧轨可用"] ? "可用" : "禁用"}</span>
          </div>
          <div className="row" style={{ marginTop: "0.3rem" }}>
            <span className="muted">
              口径回放：{receipt["口径回放"]["可重放"]
                ? `${receipt["口径回放"]["重算落库模式"]} / ${receipt["口径回放"]["可走轨"]}（${receipt["口径回放"]["重放一致"] ? "一致" : "不一致"}）`
                : receipt["口径回放"]["说明"]}
            </span>
          </div>
        </div>
      )}

      <table style={{ marginTop: "1rem" }}>
        <thead>
          <tr>
            <th>ID</th><th>设备</th><th>请求模式</th><th>落库模式</th><th>缺口/阈值</th><th>超阈</th>
            <th>口径</th><th>可走轨</th><th>完成条</th><th>入缓变</th><th>状态</th><th>目标ms</th><th>动作</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id} className={t["口径一致"] === false ? "row-bad" : ""}>
              <td>{t.id}</td>
              <td>{t.device_id}</td>
              <td>{t["请求模式"]}</td>
              <td><span className={modeBadge(t["落库模式"])}>{t["落库模式"]}</span></td>
              <td className="mono">{t["缺口ms"] ?? "—"} / {t["阈值ms"] ?? "—"}</td>
              <td>{t["超阈"] == null ? "—" : t["超阈"] ? "是" : "否"}</td>
              <td>{t["口径"] || "—"}</td>
              <td><span className={trackBadge(t["可走轨"])}>{t["可走轨"] || "—"}</span></td>
              <td>
                <span className={t["完成条"] === "亮" ? "badge ok" : "badge"}>
                  {t["完成条"] === "亮" ? "亮" : "熄"}
                </span>
              </td>
              <td>
                {t["落库模式"] !== "缓变" ? "—"
                  : t["入缓变未完成"] ? <span className="badge warn">未完成</span>
                  : t["入缓变完成"] ? <span className="badge ok">已齐</span>
                  : <span className="badge">已离途</span>}
              </td>
              <td>{t.status}</td>
              <td className="mono">{t.target_ms}</td>
              <td className="row" style={{ marginTop: 0 }}>
                <button disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/收口`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>收口</button>
                <button className="warn" disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/失败回滚`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>回滚</button>
                <button onClick={() => inspect(t.id)}>详情/探针</button>
                <button onClick={() => replay(t.id)}>口径回放</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {detail && probe && (
        <div className="card" style={{ marginTop: "0.8rem" }}>
          <div className="metric-label">校时单详情 · 单 #{detail.id}（库内快照）</div>
          <div className="row" style={{ marginTop: "0.35rem" }}>
            <span className="badge">请求 {detail["请求模式"]}</span>
            <span className={modeBadge(detail["落库模式"])}>落库 {detail["落库模式"]}</span>
            <span className="badge">缺口 {detail["缺口ms"]} ms / 阈值 {detail["阈值ms"]} ms</span>
            <span className="badge">来源 {detail.gap_source || "—"}</span>
            <span className="badge">口径 {detail["口径"] || "—"}</span>
            {detail["口径一致"] === false && <span className="badge warn">错账：{detail["错账"]}</span>}
          </div>
          <div className="row" style={{ marginTop: "0.35rem" }}>
            <span className="metric-label" style={{ margin: 0 }}>可走轨探针</span>
            <span className={trackBadge(probe["可走轨"])}>可走 {probe["可走轨"]}</span>
            <span className={probe["拨轨可用"] ? "badge ok" : "badge"}>拨轨{probe["拨轨可用"] ? "可用" : "禁用"}</span>
            <span className={probe["拧轨可用"] ? "badge ok" : "badge"}>拧轨{probe["拧轨可用"] ? "可用" : "禁用"}</span>
          </div>
          <div className="muted mono" style={{ marginTop: "0.3rem" }}>{detail.resolution_reason}</div>
        </div>
      )}

      {Object.keys(replays).length > 0 && (
        <div className="card" style={{ marginTop: "0.8rem" }}>
          <div className="metric-label">口径回放（库内快照，不读当前钟规）</div>
          {Object.values(replays).map((r) => (
            <div key={r["单号"]} className="row" style={{ marginTop: "0.35rem" }}>
              <span className="badge">单 #{r["单号"]}</span>
              {r["可重放"] ? (
                <>
                  <span className="badge">请求 {r["请求模式"]}</span>
                  <span className={modeBadge(r["重算落库模式"])}>重算 {r["重算落库模式"]}</span>
                  <span className={trackBadge(r["可走轨"])}>可走 {r["可走轨"]}</span>
                  <span className={r["重放一致"] ? "badge ok" : "badge warn"}>{r["重放一致"] ? "一致" : "不一致"}</span>
                  <span className="muted">{r["说明"]}</span>
                </>
              ) : (
                <span className="badge warn">{r["说明"]}</span>
              )}
            </div>
          ))}
        </div>
      )}

      {err && <div className="err">{err}</div>}
    </div>
  );
}
