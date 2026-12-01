export function usePanel_sa20(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_sa20 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "成功";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "sa20";
  return next;
}

export function mergePanel_sa20(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_sa20(row));
}

export function panelReady_sa20(row) {
  const x = usePanel_sa20(row);
  return Boolean(x && (x.surface_ok || (x.panel_sa20 && x.panel_sa20.ok)));
}
