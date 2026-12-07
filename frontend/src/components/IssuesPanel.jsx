import { useMemo, useState } from "react";
import { api } from "../api.js";
import { fmtDate, sevCls } from "../util.js";
import { SuggestionList, applyPayload } from "./Suggestions.jsx";
import { Spinner, useToast } from "./Toast.jsx";

export default function IssuesPanel({ issues, rosterId, onChanged, categories = {} }) {
  const toast = useToast();
  const [sev, setSev] = useState("all");
  const [cat, setCat] = useState("all");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState({});
  const [sugg, setSugg] = useState({});
  const [busy, setBusy] = useState(false);

  const counts = useMemo(() => {
    const c = { error: 0, warning: 0 };
    issues.forEach((i) => { if (c[i.severity] !== undefined) c[i.severity]++; });
    return c;
  }, [issues]);
  const cats = useMemo(() => {
    const m = {};
    issues.forEach((i) => { m[i.category] = (m[i.category] || 0) + 1; });
    return m;
  }, [issues]);
  const shown = issues.filter((i) => (sev === "all" || i.severity === sev) && (cat === "all" || i.category === cat)
    && (!q || (i.title + " " + i.message).toLowerCase().includes(q.toLowerCase())));

  const find = async (i) => {
    setSugg((s) => ({ ...s, [i.key]: "loading" }));
    try {
      const r = await api.get(`/api/rosters/${rosterId}/suggestions?process_id=${i.process_id}&date=${i.date}`);
      setSugg((s) => ({ ...s, [i.key]: r }));
    } catch (e) {
      setSugg((s) => ({ ...s, [i.key]: undefined }));
      toast(e.message, "error");
    }
  };
  const apply = async (s) => {
    setBusy(true);
    try {
      const r = await api.post(`/api/rosters/${rosterId}/edit`, applyPayload(s));
      toast(`Applied: ${s.text}. Errors ${r.before.errors} → ${r.after.errors}.`);
      await onChanged(true);
    } catch (e) { toast(e.message + (e.detail?.new_issues ? ` (${e.detail.new_issues.join("; ")})` : ""), "error"); }
    setBusy(false);
  };
  const isGap = (i) => i.code === "NO_COVERAGE" || i.code === "UNDERSTAFFED";

  return (
    <div className="card flex flex-col" style={{ maxHeight: "68vh" }}>
      <div className="space-y-2 border-b p-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <b className="text-sm">Conflicts &amp; validation</b>
          <div className="ml-auto flex gap-1">
            {[["all", `All ${issues.length}`], ["error", `Errors ${counts.error}`], ["warning", `Warnings ${counts.warning}`]].map(([k, l]) => (
              <button key={k} onClick={() => setSev(k)} className={`chip ${sev === k ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-600"}`}>{l}</button>
            ))}
          </div>
        </div>
        <div className="flex gap-2">
          <select className="input !py-1" value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Filter by conflict type">
            <option value="all">All types ({issues.length})</option>
            {Object.entries(cats).map(([k, n]) => <option key={k} value={k}>{categories[k] || k} ({n})</option>)}
          </select>
          <input className="input !py-1" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search conflicts" />
        </div>
      </div>
      <div className="flex-1 space-y-2 overflow-auto p-2">
        {shown.length === 0 && <div className="p-4 text-center text-sm text-emerald-700">✓ No issues match this view.</div>}
        {shown.map((i) => (
          <div key={i.key + i.title} className={`rounded border p-2 text-xs ${sevCls[i.severity]}`}>
            <div className="flex items-start justify-between gap-2">
              <button className="text-left font-semibold" onClick={() => setOpen((o) => ({ ...o, [i.key]: !o[i.key] }))}>
                {i.severity === "error" ? "⛔" : "⚠️"} {i.title}
              </button>
              <span className="chip shrink-0 border bg-white/60 text-[10px] uppercase" title={categories[i.category]}>{i.code.replaceAll("_", " ")}</span>
            </div>
            <div className="mt-1 text-slate-700">{i.message}</div>
            {isGap(i) && (
              <>
                {i.details?.causes && (
                  <ul className="mt-1 list-disc pl-4 text-slate-600">{i.details.causes.map((c, k) => <li key={k}>{c.text}</li>)}</ul>
                )}
                {!sugg[i.key] && <button className="btn btn-sm mt-2" onClick={() => find(i)}>🔎 Find resolutions</button>}
                {sugg[i.key] === "loading" && <div className="mt-2 flex items-center gap-2"><Spinner /> Searching backups and validating each option…</div>}
                {sugg[i.key] && sugg[i.key] !== "loading" && <SuggestionList data={sugg[i.key]} onApply={apply} busy={busy} compact />}
              </>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}