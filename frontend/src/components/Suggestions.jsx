import { fmtDate } from "../util.js";

const KIND = {
  ADD_WORK: "adds a working day", SWAP_OFF: "swaps a weekly off", "ADD_WORK+ASSIGN": "adds a day + backup assignment",
  "SWAP_OFF+ASSIGN": "swap + backup assignment", "ASSIGN_ONLY+ASSIGN": "assigns an already-working person",
  ASSIGN_ONLY: "assigns an already-working person", REPLAN: "multi-person re-plan",
};

function Impact({ i }) {
  return (
    <div className="mt-1 rounded bg-slate-50 p-1.5 text-[11px] text-slate-700">
      <b>Validated impact:</b> errors {i.errors_before} → <b className={i.errors_after < i.errors_before ? "text-emerald-700" : ""}>{i.errors_after}</b>
      {" · "}coverage {i.coverage_before}% → <b>{i.coverage_after}%</b>
      {i.resolved?.length > 0 && <div className="text-emerald-700">✔ resolves: {i.resolved.slice(0, 3).join("; ")}</div>}
      {i.new_warnings?.length > 0 && <div className="text-amber-700">⚠ new warning: {i.new_warnings.slice(0, 2).join("; ")}</div>}
    </div>
  );
}

/** Resolution options for one coverage gap (response of GET /suggestions). Unsafe options can't be applied. */
export function SuggestionList({ data, onApply, busy, compact = false }) {
  if (!data) return null;
  const gap = data.gap;
  return (
    <div className="mt-2 space-y-2">
      {gap && !compact && (
        <div className="rounded border border-slate-200 bg-white p-2 text-xs">
          <div className="font-semibold text-slate-700">{gap.process} · {fmtDate(gap.date)} — needs {gap.required}, has {gap.covered}</div>
          {gap.unavailable_assigned.length > 0
            ? <div className="mt-0.5 text-slate-600">Unavailable assigned: {gap.unavailable_assigned.map((u) => `${u.name} (${u.status.toLowerCase()}${u.role === "BACKUP" ? ", backup" : ""})`).join("; ")}</div>
            : <div className="mt-0.5 text-red-600">Nobody is assigned to this process.</div>}
        </div>
      )}
      {data.suggestions.length === 0 && (
        <div className="rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700">
          No safe automatic resolution exists. Needs a manager decision: add a backup resource, move someone’s weekly off, or change the client requirement.
        </div>
      )}
      {data.suggestions.map((s, i) => (
        <div key={i} className="rounded border border-slate-200 bg-white p-2 text-xs">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="font-semibold text-slate-800">{s.text}</div>
              <div className="mt-0.5 flex flex-wrap gap-1">
                <span className={`chip ${s.resolves ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>{s.resolves ? "fully resolves the gap" : "partial"}</span>
                <span className="chip bg-slate-100 text-slate-600">{s.role === "CROSS_COVER" ? "cross-cover (same pod)" : s.role.toLowerCase()}</span>
                <span className="chip bg-slate-100 text-slate-600">{KIND[s.kind] || s.kind}</span>
              </div>
              {s.candidate?.assigned_to && (
                <div className="mt-1 text-[11px] text-slate-500">
                  Currently {String(s.candidate.currently).toLowerCase()} · {s.candidate.works_that_week_after} that week · assigned to: {s.candidate.assigned_to.join("; ")}
                </div>
              )}
              {s.candidate?.scope && <div className="mt-1 text-[11px] text-slate-500">Scope: {s.candidate.scope}</div>}
              {s.kind === "REPLAN" && s.side_effects.length > 0 && <ul className="mt-1 list-disc pl-4 text-[11px] text-slate-600">{s.side_effects.map((x, j) => <li key={j}>{x}</li>)}</ul>}
              {s.kind !== "REPLAN" && s.side_effects.map((x, j) => <div key={j} className="mt-1 text-amber-700">⚠ {x}</div>)}
              <Impact i={s.impact} />
            </div>
            <button className="btn btn-primary btn-sm shrink-0" disabled={busy} onClick={() => onApply(s)}>Apply</button>
          </div>
        </div>
      ))}
      {data.unsafe?.length > 0 && (
        <div className="rounded border border-red-200 bg-red-50/60 p-2 text-[11px] text-red-800">
          <div className="font-semibold">Blocked – would create another coverage conflict (cannot be applied)</div>
          <ul className="ml-4 list-disc">{data.unsafe.map((u, i) => <li key={i}><b>{u.name}</b>: {u.unsafe_reason}</li>)}</ul>
        </div>
      )}
      {data.rejected?.length > 0 && (
        <details className="text-[11px] text-slate-500">
          <summary className="cursor-pointer">Why others can’t help ({data.rejected.length})</summary>
          <ul className="ml-4 list-disc">{data.rejected.map((r, i) => <li key={i}><b>{r.name}</b>: {r.reason}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

/** Body for POST /edit – guard=true makes the server refuse anything that would create a new mandatory conflict. */
export function applyPayload(s, note) {
  return {
    edits: s.changes.map((c) => ({ employee_id: c.employee_id, date: c.date, status: c.to, lock: true })),
    add_assignment: s.add_assignment || null,
    guard: true, source: "resolution", note: note || s.text,
  };
}