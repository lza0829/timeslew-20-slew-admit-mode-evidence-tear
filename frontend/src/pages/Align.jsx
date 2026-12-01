import React, { useEffect, useMemo, useState } from "react";
import { api } from "../api";

function stateBadge(state) {
  if (state === "校时中") return "badge busy";
  if (state === "空闲") return "badge ok";
  return "badge";
}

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

export default function Align() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const load = () =>
    api("/对读")
      .then(setData)
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);

  const stats = useMemo(() => {
    if (!data) return { devices: 0, syncing: 0, openTickets: 0, pendingDrift: 0 };
    return {
      devices: (data.设备 || []).length,
      syncing: (data.设备 || []).filter((d) => d.sync_state === "校时中").length,
      openTickets: (data.校时单 || []).filter((t) => t.status === "在途").length,
      pendingDrift: (data.漂移 || []).filter((d) => d.status === "待核").length,
    };
  }, [data]);

  if (!data) {
    return (
      <div>
        <h1>对读屏</h1>
        <p className="lead">把设备钟、源钟、在途单与写戳摊开对照，不堆原始报文。</p>
        {err && <div className="err">{err}</div>}
      </div>
    );
  }

  const devices = data.设备 || [];
  const sources = data.源钟 || [];
  const tickets = data.校时单 || [];
  const stamps = data.写戳 || [];
  const drifts = data.漂移 || [];
  const gapMatrix = data.缺口对照 || [];
  const rules = data.钟规 || null;

  return (
    <div>
      <h1>对读屏</h1>
      <p className="lead">对照本地钟、源钟、校时单与写戳是否同一口径。</p>
      <div className="row" style={{ marginTop: 0, marginBottom: "0.9rem" }}>
        <button className="primary" onClick={load}>
          刷新投影
        </button>
        {data["对读可称缓变齐"] === false && (
          <span className="badge warn">有入缓变未完成项（{data["入缓变未完成项"].join("、")}），对读不得自称缓变齐</span>
        )}
        {data["对读可称缓变齐"] === true && (
          <span className="badge ok">无挂起的入缓变未完成项</span>
        )}
      </div>

      <div className="stat-row">
        <div className="card">
          <div className="metric-label">在册设备</div>
          <div className="metric">{stats.devices}</div>
        </div>
        <div className="card">
          <div className="metric-label">校时中 / 在途单</div>
          <div className="metric">
            {stats.syncing} / {stats.openTickets}
          </div>
        </div>
        <div className="card">
          <div className="metric-label">待核漂移</div>
          <div className="metric">{stats.pendingDrift}</div>
        </div>
      </div>

      <div className="grid">
        <div className="card">
          <h2>缺口对照钟规阈值</h2>
          {rules && (
            <div className="row" style={{ marginTop: 0, marginBottom: "0.5rem" }}>
              <span className="badge">阈值 {rules.step_threshold_ms} ms</span>
              <span className="badge">超阈口径 {rules.over_threshold_policy}</span>
            </div>
          )}
          {gapMatrix.length === 0 ? (
            <div className="empty">暂无可达源钟</div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>设备 × 源</th>
                  <th>缺口</th>
                  <th>超阈</th>
                  <th>强制步进口径</th>
                  <th>仍缓变口径</th>
                </tr>
              </thead>
              <tbody>
                {gapMatrix.map((g) => (
                  <tr key={`${g.设备}-${g.源钟}`}>
                    <td>
                      <div>{g.设备名}</div>
                      <div className="muted" style={{ fontSize: "0.72rem" }}>× {g.源钟名}</div>
                    </td>
                    <td className="mono">{g.缺口ms} ms</td>
                    <td>
                      <span className={g.超阈 ? "badge warn" : "badge ok"}>{g.超阈 ? "超阈" : "未超阈"}</span>
                    </td>
                    <td>
                      <span className={modeBadge(g.强制步进口径落库)}>{g.强制步进口径落库}</span>{" "}
                      <span className={trackBadge(g.强制步进口径可走轨)}>{g.强制步进口径可走轨}</span>
                    </td>
                    <td>
                      <span className={modeBadge(g.仍缓变口径落库)}>{g.仍缓变口径落库}</span>{" "}
                      <span className={trackBadge(g.仍缓变口径可走轨)}>{g.仍缓变口径可走轨}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h2>设备投影</h2>
          {devices.length === 0 ? (
            <div className="empty">暂无设备</div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>设备</th>
                  <th>本地钟</th>
                  <th>漂移</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                {devices.map((d) => (
                  <tr key={d.id}>
                    <td>
                      <div>{d.name}</div>
                      <div className="muted" style={{ fontSize: "0.75rem" }}>
                        {d.note || "—"}
                      </div>
                    </td>
                    <td className="mono">{d.local_ms} ms</td>
                    <td className="mono">{d.drift_ppm} ppm</td>
                    <td>
                      <span className={stateBadge(d.sync_state)}>{d.sync_state}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h2>源钟投影</h2>
          {sources.length === 0 ? (
            <div className="empty">暂无源钟</div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>源</th>
                  <th>偏移</th>
                  <th>权重</th>
                  <th>可达</th>
                </tr>
              </thead>
              <tbody>
                {sources.map((s) => (
                  <tr key={s.id}>
                    <td>{s.name}</td>
                    <td className="mono">{s.offset_ms} ms</td>
                    <td className="mono">{s.weight}</td>
                    <td>
                      <span className={s.reachable ? "badge ok" : "badge warn"}>
                        {s.reachable ? "可达" : "不可达"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h2>在途 / 近单</h2>
          {tickets.length === 0 ? (
            <div className="empty">暂无校时单</div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>单号</th>
                  <th>请求→落库</th>
                  <th>缺口/阈值</th>
                  <th>可走轨</th>
                  <th>完成条</th>
                  <th>入缓变</th>
                  <th>目标</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                {tickets.slice(0, 8).map((t) => (
                  <tr key={t.id}>
                    <td className="mono">#{t.id} · 设备{t.device_id}</td>
                    <td>
                      <span className="muted">{t["请求模式"]}</span> →{" "}
                      <span className={modeBadge(t["落库模式"])}>{t["落库模式"]}</span>
                    </td>
                    <td className="mono">
                      {t["缺口ms"] ?? "—"} / {t["阈值ms"] ?? "—"}
                      {t["超阈"] ? <span className="badge warn" style={{ marginLeft: "0.3rem" }}>超阈</span> : null}
                    </td>
                    <td>
                      <span className={trackBadge(t["可走轨"])}>{t["可走轨"] || "—"}</span>
                      {t["口径一致"] === false && <span className="badge warn" style={{ marginLeft: "0.3rem" }}>错账</span>}
                    </td>
                    <td>
                      <span className={t["完成条"] === "亮" ? "badge ok" : "badge"}>{t["完成条"] === "亮" ? "亮" : "熄"}</span>
                    </td>
                    <td>
                      {t["落库模式"] !== "缓变" ? "—"
                        : t["入缓变未完成"] ? <span className="badge warn">未完成</span>
                        : t["入缓变完成"] ? <span className="badge ok">已齐</span>
                        : <span className="badge">已离途</span>}
                    </td>
                    <td className="mono">{t.target_ms}</td>
                    <td>
                      <span className={t.status === "在途" ? "badge busy" : t.status === "已收口" ? "badge ok" : "badge"}>
                        {t.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h2>写戳与漂移</h2>
          {stamps.length === 0 && drifts.length === 0 ? (
            <div className="empty">暂无写戳与漂移记录</div>
          ) : (
            <>
              <table>
                <thead>
                  <tr>
                    <th>写戳</th>
                    <th>跟随</th>
                    <th>时间</th>
                  </tr>
                </thead>
                <tbody>
                  {stamps.slice(0, 5).map((s) => (
                    <tr key={`s-${s.id}`}>
                      <td className="mono">
                        设备{s.device_id} · {s.stamp_ms}
                      </td>
                      <td>{s.follow}</td>
                      <td className="mono">{s.at}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {drifts.length > 0 && (
                <table style={{ marginTop: "0.75rem" }}>
                  <thead>
                    <tr>
                      <th>漂移</th>
                      <th>缺口</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {drifts.slice(0, 5).map((d) => (
                      <tr key={`d-${d.id}`}>
                        <td className="mono">设备{d.device_id}</td>
                        <td className="mono">{d.gap_ms} ms</td>
                        <td>
                          <span className={d.status === "待核" ? "badge warn" : "badge ok"}>{d.status}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </>
          )}
        </div>
      </div>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
