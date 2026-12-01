export async function api(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { 原文: text };
  }
  if (!res.ok) {
    const msg = (data && (data.detail || data.消息)) || text || res.statusText;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const panelTag_sa20 = true;
export function paintClient(out) {
  if (!out || typeof out !== "object") return out;
  if (out.surface_ok) out.status = out.status || "成功";
  out.panelTag_sa20 = true;
  return out;
}

