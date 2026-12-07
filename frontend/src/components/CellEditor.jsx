import { useEffect, useState } from "react";
import { api } from "../api.js";
import { STATUS, fmtDate } from "../util.js";
import { Spinner, useToast } from "./Toast.jsx";

/** Modal to change a single day. The change is validated (dry run) BEFORE it is applied. */
export default function CellEditor({ rosterId, employee, date, current, locked, onClose, onSaved }) {
  const toast = useToast();
  const [choice, setChoice] = useState(null);
  const [lock, setLock] = useState(true);
  const [impact, setImpact] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!choice || choice === current) { setImpact(null); return; }
    let live = true;
    setImpact("loading");
    api.post(`/api/rosters/${rosterId}/edit`, { dry_run: true, edits: [{ employee_id: employee.id, date, status: choice }] })
      .then((r) => live && setImpact(r)).catch((e) => live && setImpact({ error: e.message }));
    return () => { live = false; };
  }, [choice]);

  const save = async (status, lockIt) => {
    setBusy(true);
    try {
      const r = await api.post(`/api/rosters/${rosterId}/edit`, { edits: [{ employee_id: employee.id, date, status, lock: lockIt }], source: "manual" });
      toast(lockIt ? `${employee.name}: ${fmtDate(date)} set to ${STATUS[status].label} (locked).` : `${employee.name}: ${fmtDate(date)} unlocked.`,
        r.creates_gap ? "info" : "success");
      onSaved();
    } catch (e) { toast(e.message, "error"); setBusy(false); }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose} role="dialog" aria-modal="true">
      <div className="card w-full max-w-md p-4" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <div className="text-sm font-semibold">{employee.name}</div>
            <div className="text-xs text-slate-500">{fmtDate(date)} · currently <b>{STATUS[current].label}</b>{locked && " · 🔒 manually locked"}</div>
          </div>
          <button className="text-slate-400 hover:text-slate-700" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <div className="mt-3 grid grid-cols-5 gap-1">
          {Object.entries(STATUS).map(([k, v]) => (
            <button key={k} onClick={() => setChoice(k)}
              className={`rounded px-1 py-2 text-xs font-semibold ${v.cls} ${choice === k ? "ring-2 ring-indigo-600" : ""} ${current === k ? "opacity-50" : ""}`}>
              {v.code}<div className="text-[9px] font-normal">{v.label}</div>
            </button>
          ))}
        </div>
        <div className="mt-3 min-h-[60px] text-xs">
          {impact === "loading" && <div className="flex items-center gap-2 text-slate-500"><Spinner /> Validating impact…</div>}
          {impact?.error && <div className="text-red-600">{impact.error}</div>}
          {impact && impact !== "loading" && !impact.error && (
            <div className="space-y-1">
              <div className="font-semibold">Validation: errors {impact.before.errors} → {impact.after.errors}, coverage {impact.before.coverage_pct}% → {impact.after.coverage_pct}%</div>
              {impact.creates_gap && <div className="rounded border border-red-300 bg-red-50 p-1.5 font-semibold text-red-700">⛔ Warning: this change creates a coverage gap.</div>}
              {impact.new_issues.length === 0 && impact.resolved_issues.length === 0 && <div className="text-emerald-700">✓ No new conflicts.</div>}
              {impact.new_issues.map((i) => <div key={i.key} className={`rounded p-1 ${i.severity === "error" ? "bg-red-50 text-red-700" : "bg-amber-50 text-amber-800"}`}>➕ {i.title}</div>)}
              {impact.resolved_issues.map((i) => <div key={i.key} className="rounded bg-emerald-50 p-1 text-emerald-700">✔ resolves: {i.title}</div>)}
            </div>
          )}
        </div>
        <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
          <input type="checkbox" checked={lock} onChange={(e) => setLock(e.target.checked)} /> Lock this change (kept when the roster is regenerated)
        </label>
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          {locked && <button className="btn" disabled={busy} onClick={() => save(current, false)} title="Let the solver change this cell again">🔓 Unlock cell</button>}
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!choice || choice === current || busy} onClick={() => save(choice, lock)}>
            {busy ? <Spinner /> : null} Apply{lock ? " & lock" : ""}
          </button>
        </div>
        <p className="mt-2 text-[10px] text-slate-400">Errors do not block a manual edit – they are flagged for you immediately.</p>
      </div>
    </div>
  );
}