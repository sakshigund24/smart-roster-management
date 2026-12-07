import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Spinner } from "../components/Toast.jsx";

const color = { config: "bg-slate-100 text-slate-700", generate: "bg-indigo-100 text-indigo-700", minimal: "bg-indigo-100 text-indigo-700",
  edit: "bg-sky-100 text-sky-700", resolution: "bg-teal-100 text-teal-800", leave: "bg-orange-100 text-orange-800",
  publish: "bg-emerald-100 text-emerald-700", change: "bg-amber-100 text-amber-800", notification: "bg-rose-100 text-rose-700", compare: "bg-violet-100 text-violet-700" };
const LABEL = { config: "Setup change", generate: "Generation", minimal: "Minimal change", edit: "Manual edit", resolution: "Resolution", leave: "Leave", publish: "Publish", change: "Handle a change", notification: "Notification", compare: "Compare plans" };

export default function ActivityPage() {
  const [rows, setRows] = useState(null);
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { setRows(null); api.get(`/api/activity?limit=300${kind ? `&kind=${kind}` : ""}`).then(setRows).catch(() => setRows([])); }, [kind]);
  const shown = (rows || []).filter((r) => !q || (r.message + (r.actor || "") + (r.employees || []).join(" ")).toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="mx-auto max-w-5xl p-3 sm:p-4">
      <h2 className="text-lg font-semibold">Activity &amp; notifications</h2>
      <p className="mb-3 text-sm text-slate-500">Audit trail of generations, minimal-change updates, manual edits, leave approvals, conflict resolutions, setup changes and publishing – with who did it and when. Changes to a <b>published</b> roster raise a notification for pod leads.</p>
      <div className="mb-2 flex flex-wrap gap-2">
        <select className="input !w-auto" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Filter by action">
          <option value="">All actions</option>{Object.entries(LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input className="input !w-64" placeholder="Search by employee, manager or text…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {!rows && <div className="flex items-center gap-2 p-4 text-sm text-slate-500"><Spinner /> Loading…</div>}
      <div className="card divide-y">
        {shown.map((r) => (
          <div key={r.id} className="flex flex-col gap-1 p-2 text-sm sm:flex-row sm:items-start sm:gap-3">
            <span className={`chip w-32 shrink-0 justify-center ${color[r.kind] || "bg-slate-100"}`}>{LABEL[r.kind] || r.kind}</span>
            <div className="min-w-0 flex-1">
              <div className="break-words">{r.message}</div>
              <div className="mt-0.5 flex flex-wrap gap-x-3 text-[11px] text-slate-500">
                {r.actor && <span>👤 {r.actor}</span>}
                {r.employees?.length > 0 && <span>Employees: {r.employees.slice(0, 5).join(", ")}{r.employees.length > 5 ? "…" : ""}</span>}
              </div>
            </div>
            <div className="shrink-0 text-xs text-slate-400">{new Date(r.ts).toLocaleString()}</div>
          </div>))}
        {rows && shown.length === 0 && <div className="p-4 text-center text-sm text-slate-500">No activity matches.</div>}
      </div>
    </div>
  );
}