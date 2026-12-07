import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { Spinner, useToast } from "../components/Toast.jsx";
import { STATUS, fmtDate, MONTHS, pad } from "../util.js";

const STEPS = ["Enter / approve leave", "Affected brands & processes", "Roster recalculated", "Coverage gaps", "Backup options", "Validated", "Accept or reject", "Saved"];

/** Complete change-management workflow: nothing is written until the manager accepts. */
export default function WhatIfPage({ ref_, month }) {
  const toast = useToast();
  const { year, month: mo } = month;
  const [rid, setRid] = useState(null);
  const [emp, setEmp] = useState("");
  const [from, setFrom] = useState(`${year}-${pad(mo)}-09`);
  const [to, setTo] = useState(`${year}-${pad(mo)}-10`);
  const [type, setType] = useState("LEAVE");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState([]);
  const [res, setRes] = useState(null);
  const [choice, setChoice] = useState({});      // gap key -> suggestion index (-1 = none)
  const [approach, setApproach] = useState("gaps");
  const [busy, setBusy] = useState("");
  const [saved, setSaved] = useState(null);
  const [step, setStep] = useState(1);

  const loadPending = () => api.get("/api/leaves").then((ls) => setPending(ls.filter((l) => l.status === "PENDING" && l.date.startsWith(`${year}-${pad(mo)}`)))).catch(() => {});
  useEffect(() => {
    setFrom(`${year}-${pad(mo)}-09`); setTo(`${year}-${pad(mo)}-10`); setRes(null); setSaved(null); setStep(1);
    api.get(`/api/rosters/by-month/${year}/${mo}`).then((r) => setRid(r.roster.id)).catch(() => setRid(null));
    loadPending();
  }, [year, mo]);
  useEffect(() => { if (!emp && ref_.employees.length) setEmp(String((ref_.employees.find((e) => e.name === "Aarav Mehta") || ref_.employees[0]).id)); }, [ref_]);
  const nameOf = useMemo(() => Object.fromEntries(ref_.employees.map((e) => [e.id, e.name])), [ref_]);

  const dates = () => {
    const out = []; const a = new Date(from + "T00:00:00"), b = new Date(to + "T00:00:00");
    for (let d = new Date(a); d <= b && out.length < 31; d.setDate(d.getDate() + 1)) out.push(`${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`);
    return out;
  };
  const body = () => ({ employee_id: Number(emp), dates: dates(), type, reason: reason || undefined });

  const analyse = async () => {
    setBusy("a"); setSaved(null); setRes(null);
    try {
      const r = await api.post(`/api/rosters/${rid}/impact`, body());
      setRes(r); setStep(6);
      const ch = {}; r.gaps.forEach((g) => { ch[g.issue.key] = g.suggestions.length ? 0 : -1; }); setChoice(ch);
      setApproach(r.gaps.length && r.gaps.every((g) => g.suggestions.length) ? "gaps" : r.auto_plan?.changes?.length ? "auto" : "record");
    } catch (e) { toast(e.message, "error"); }
    setBusy("");
  };

  const plan = useMemo(() => {
    if (!res) return { changes: [], assigns: [], text: "" };
    if (approach === "auto") return { changes: res.auto_plan.changes.map((c) => ({ employee_id: c.employee_id, date: c.date, status: c.to })), assigns: [], text: `${res.auto_plan.changes.length} cell(s) re-planned` };
    if (approach === "record") return { changes: [], assigns: [], text: "only the absence is recorded; gaps stay flagged" };
    const changes = {}, assigns = {}; let n = 0;
    res.gaps.forEach((g) => {
      const s = g.suggestions[choice[g.issue.key]];
      if (!s) return; n++;
      s.changes.forEach((c) => { changes[`${c.employee_id}|${c.date}`] = { employee_id: c.employee_id, date: c.date, status: c.to }; });
      if (s.add_assignment) assigns[`${s.add_assignment.employee_id}|${s.add_assignment.process_id}`] = s.add_assignment;
    });
    return { changes: Object.values(changes), assigns: Object.values(assigns), text: `${n} of ${res.gaps.length} gap(s) resolved with the selected backups` };
  }, [res, approach, choice]);

  const accept = async () => {
    setBusy("acc"); setStep(8);
    try {
      const r = await api.post(`/api/rosters/${rid}/apply-change`, { ...body(), mode: approach === "record" ? "record_only" : "apply_plan", changes: plan.changes, add_assignments: plan.assigns });
      setSaved(r.change_result); setRes(null); loadPending(); setStep(8);
      toast(`Saved. Coverage gaps ${r.change_result.before.coverage_gaps} → ${r.change_result.after.coverage_gaps}; ${r.change_result.changes.length} other cell(s) changed.`);
    } catch (e) { setStep(7); toast(e.message + (e.detail?.new_issues ? ` — ${e.detail.new_issues.join("; ")}` : ""), "error"); }
    setBusy("");
  };
  const reject = () => { setRes(null); setStep(1); toast("Change rejected – nothing was saved.", "info"); };
  const rejectRequest = async (l) => {
    try { await api.patch(`/api/leaves/${l.id}`, { status: "REJECTED" }); toast(`Leave request of ${nameOf[l.employee_id]} rejected.`, "info"); loadPending(); }
    catch (e) { toast(e.message, "error"); }
  };

  if (!rid) return <div className="p-8 text-sm text-slate-500">Generate the {MONTHS[mo - 1]} {year} roster first (Roster tab), then come back to handle a change.</div>;
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-3 sm:p-4">
      <div>
        <h2 className="text-lg font-semibold">Handle a change after the roster is generated</h2>
        <p className="text-sm text-slate-500">Approve or enter leave for someone. The system finds every brand/process they carry, recalculates only the affected part of the roster, lists the gaps, suggests available backups, validates everything, and saves only when you accept.</p>
      </div>
      <ol className="flex flex-wrap gap-1 text-[11px]">
        {STEPS.map((s, i) => (
          <li key={s} className={`rounded-full px-2 py-0.5 ${i + 1 < step ? "bg-emerald-100 text-emerald-800" : i + 1 === step ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-500"}`}>{i + 1}. {s}</li>
        ))}
      </ol>

      {pending.length > 0 && (
        <div className="card p-3">
          <div className="mb-1 text-sm font-semibold">Pending leave requests ({pending.length})</div>
          <div className="space-y-1">
            {pending.map((l) => (
              <div key={l.id} className="flex flex-wrap items-center gap-2 text-sm">
                <span><b>{nameOf[l.employee_id]}</b> · {fmtDate(l.date)} · {l.type.replace("_", " ").toLowerCase()}{l.reason ? ` · ${l.reason}` : ""}</span>
                <button className="btn btn-sm ml-auto" onClick={() => { setEmp(String(l.employee_id)); setFrom(l.date); setTo(l.date); setType(l.type); setReason(l.reason || ""); setRes(null); setStep(1); }}>Review &amp; approve…</button>
                <button className="btn btn-sm text-red-600" onClick={() => rejectRequest(l)}>Reject</button>
              </div>))}
          </div>
        </div>
      )}

      <div className="card grid gap-3 p-4 sm:grid-cols-2 md:grid-cols-6">
        <div className="md:col-span-2"><label className="label">Employee</label>
          <select className="input" value={emp} onChange={(e) => setEmp(e.target.value)}>
            {ref_.employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}</select></div>
        <div><label className="label">From</label><input type="date" className="input" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
        <div><label className="label">To</label><input type="date" className="input" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></div>
        <div><label className="label">Type</label>
          <select className="input" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="LEAVE">Approved leave</option><option value="COMP_OFF">Comp-off</option><option value="SICK">Sick leave</option></select></div>
        <div><label className="label">Reason</label><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="optional" /></div>
        <div className="sm:col-span-2 md:col-span-6"><button className="btn btn-primary" disabled={!!busy || !emp} onClick={analyse}>{busy === "a" ? <><Spinner /> Analysing…</> : "Analyse impact"}</button>
          <span className="ml-2 text-xs text-slate-500">Nothing is saved by the analysis.</span></div>
      </div>

      {saved && (
        <div className="card border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900">
          <div className="font-semibold">✅ Saved to the database</div>
          <div>Coverage gaps {saved.before.coverage_gaps} → {saved.after.coverage_gaps} · errors {saved.before.errors} → {saved.after.errors} · {saved.changes.length} other cell(s) changed{saved.scope ? ` (${saved.scope})` : ""}. Reload the Roster tab to see it; it persists after refresh.</div>
        </div>
      )}

      {res && (
        <div className="space-y-3">
          <div className={`card p-4 ${res.gaps.length ? "border-red-300" : "border-emerald-300"}`}>
            <div className="font-semibold">{res.headline}</div>
            <div className="mt-1 text-sm text-slate-600">Errors {res.before.errors} → <b>{res.after.errors}</b> · coverage gaps {res.before.coverage_gaps} → <b>{res.after.coverage_gaps}</b> · coverage {res.before.coverage_pct}% → <b>{res.after.coverage_pct}%</b></div>
          </div>

          <div className="card p-3">
            <div className="mb-1 text-sm font-semibold">Brands &amp; processes this person carries on those days</div>
            {res.affected.length === 0 && <div className="text-xs text-slate-500">None of their processes operate on the selected days.</div>}
            <ul className="space-y-1 text-xs">
              {res.affected.map((a) => (
                <li key={a.process_id} className="flex flex-wrap gap-x-2">
                  <b>{a.brand} · {a.process}</b>
                  <span className="chip bg-slate-100 text-slate-600">{a.role.toLowerCase()}</span>
                  {a.sole_resource && <span className="chip bg-red-100 text-red-700">sole resource</span>}
                  <span className="text-slate-500">{a.dates.length} required day(s)</span>
                  <span className="text-slate-500">· rest of team: {a.other_team.join(", ") || "nobody"}</span>
                </li>))}
            </ul>
          </div>

          {res.new_issues.filter((i) => i.severity === "warning").slice(0, 6).map((i) => (
            <div key={i.key} className="rounded border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">⚠ {i.message}</div>))}

          {res.gaps.length === 0 && <div className="card border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900">No new coverage gap – the rest of the team absorbs this absence.</div>}

          {res.gaps.map((g) => (
            <div key={g.issue.key} className="card p-3">
              <div className="text-sm font-semibold text-red-700">⛔ {g.issue.title}</div>
              <div className="text-xs text-slate-600">{g.issue.message}</div>
              {g.suggestions.length === 0 && <div className="mt-2 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700">No safe backup found. {g.rejected?.slice(0, 3).map((r) => `${r.name}: ${r.reason}`).join(" · ")}</div>}
              <div className="mt-2 space-y-1.5">
                {g.suggestions.map((s, i) => (
                  <label key={i} className={`flex cursor-pointer items-start gap-2 rounded border p-2 text-xs ${choice[g.issue.key] === i && approach === "gaps" ? "border-indigo-500 bg-indigo-50" : "bg-white"}`}>
                    <input type="radio" name={g.issue.key} checked={choice[g.issue.key] === i} onChange={() => { setChoice({ ...choice, [g.issue.key]: i }); setApproach("gaps"); }} className="mt-0.5" />
                    <div className="min-w-0">
                      <div className="font-semibold">{s.text}</div>
                      <div className="text-slate-500">{s.candidate?.currently && <>Currently {s.candidate.currently.toLowerCase()} · {s.candidate.works_that_week_after} that week · </>}{s.role === "CROSS_COVER" ? "cross-cover from same pod" : s.role.toLowerCase()}</div>
                      <div className="mt-0.5 text-slate-700">Validated: errors {s.impact.errors_before} → <b>{s.impact.errors_after}</b>, coverage {s.impact.coverage_before}% → <b>{s.impact.coverage_after}%</b>{s.impact.new_warnings.length ? ` · new warning: ${s.impact.new_warnings[0]}` : ""}</div>
                      {s.add_assignment && <div className="text-amber-700">Adds a BACKUP assignment for this process.</div>}
                    </div>
                  </label>))}
                {g.suggestions.length > 0 && (
                  <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-500">
                    <input type="radio" name={g.issue.key} checked={choice[g.issue.key] === -1} onChange={() => setChoice({ ...choice, [g.issue.key]: -1 })} /> Leave this gap flagged
                  </label>)}
                {g.unsafe?.length > 0 && <div className="rounded border border-red-200 bg-red-50/60 p-1.5 text-[11px] text-red-800">Blocked (would create another conflict): {g.unsafe.map((u) => `${u.name} – ${u.unsafe_reason}`).join(" · ")}</div>}
              </div>
            </div>))}

          {res.auto_plan && (
            <label className={`card flex cursor-pointer items-start gap-2 p-3 ${approach === "auto" ? "border-indigo-500 bg-indigo-50" : ""}`}>
              <input type="radio" name="approach" checked={approach === "auto"} onChange={() => setApproach("auto")} className="mt-1" />
              <div>
                <div className="text-sm font-semibold">Automatic localized re-plan ({res.auto_plan.status})</div>
                <div className="text-xs text-slate-600">
                  Re-solved only <b>{res.auto_plan.scope_employees}</b> employee(s) in <b>{res.auto_plan.scope_weeks}</b> week(s) – {res.auto_plan.scope}. Changes <b>{res.auto_plan.changes.length}</b> cell(s) of other people; leaves <b>{res.auto_plan.remaining_gaps}</b> gap(s) in the month
                  {res.auto_plan.resolves_all ? " (no new gaps)." : " – cannot fully absorb the absence; remaining gaps stay flagged."}
                </div>
                <ul className="mt-1 max-h-40 overflow-auto text-xs">
                  {res.auto_plan.changes.map((c, i) => <li key={i}>• {c.employee}: {fmtDate(c.date)} {STATUS[c.from]?.code} → <b>{STATUS[c.to]?.code}</b></li>)}
                  {res.auto_plan.changes.length === 0 && <li className="text-slate-500">No other schedule needs to change.</li>}
                </ul>
              </div>
            </label>)}

          <div className="card sticky bottom-2 z-10 flex flex-wrap items-center gap-2 border-indigo-300 p-3 shadow-lg">
            <div className="text-xs text-slate-600">
              <b>Step 7 – decide:</b> saving will approve {nameOf[Number(emp)]}’s {type.replace("_", " ").toLowerCase()} for {dates().length} day(s) and {plan.text}. The server re-validates and refuses anything that creates a new conflict.
              <label className="ml-2 inline-flex items-center gap-1"><input type="radio" name="approach" checked={approach === "record"} onChange={() => setApproach("record")} /> record only</label>
            </div>
            <div className="ml-auto flex gap-2">
              <button className="btn" disabled={!!busy} onClick={reject}>Reject</button>
              <button className="btn btn-primary" disabled={!!busy} onClick={() => { setStep(7); accept(); }}>{busy === "acc" ? <><Spinner /> Saving…</> : "Accept & save"}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}