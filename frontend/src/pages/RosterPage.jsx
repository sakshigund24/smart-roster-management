import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import Grid, { Legend } from "../components/Grid.jsx";
import IssuesPanel from "../components/IssuesPanel.jsx";
import CellEditor from "../components/CellEditor.jsx";
import { Spinner, useToast } from "../components/Toast.jsx";
import { MONTHS, STATUS, STATUS_CHIP, STATUS_HELP, WEEKDAYS, fmtDate, pad, todayIso } from "../util.js";

const VIEWS = [["company", "Company"], ["pod", "Pod"], ["brand", "Brand"], ["process", "Process"], ["employee", "Employee"]];

export default function RosterPage({ ref_, month, setMonth }) {
  const toast = useToast();
  const { year, month: mo } = month;
  const [data, setData] = useState(null);
  const [missing, setMissing] = useState(false);
  const [view, setView] = useState("company");
  const [scope, setScope] = useState(null);
  const [profile, setProfile] = useState("balanced");
  const [profiles, setProfiles] = useState({});
  const [keepLocks, setKeepLocks] = useState(true);
  const [busy, setBusy] = useState("");
  const [cell, setCell] = useState(null);
  const [compare, setCompare] = useState(null);
  const [diff, setDiff] = useState(null);
  const [versions, setVersions] = useState(null);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    setErr("");
    try { setData(await api.get(`/api/rosters/by-month/${year}/${mo}`)); setMissing(false); }
    catch (e) { if (e.status === 404) { setData(null); setMissing(true); } else setErr(e.message); }
  }, [year, mo]);
  useEffect(() => { setData(null); setMissing(false); load(); }, [load]);
  useEffect(() => { api.get("/api/profiles").then(setProfiles).catch(() => {}); }, []);

  const run = async (name, fn) => { setBusy(name); setErr(""); try { await fn(); } catch (e) { setErr(e.message); toast(e.message, "error"); } setBusy(""); };
  const statusLine = (s) => `${s.summary.status} · ${s.summary.errors} error(s) · coverage ${s.summary.coverage_pct}% (${s.summary.uncovered_slots} uncovered slot(s))`;

  const generate = (first = false) => run("gen", async () => {
    const r = await api.post("/api/rosters/generate", { year, month: mo, profile, keep_locks: keepLocks, vary: !first });
    setData(r); setMissing(false);
    if (first) toast(`Roster generated: ${statusLine(r)}`);
    else { setDiff(r.diff); toast(`Regenerated – ${r.diff.count} cell(s) changed. ${statusLine(r)}`, r.summary.errors ? "info" : "success"); }
  });
  const minimal = () => run("min", async () => {
    const r = await api.post(`/api/rosters/${data.roster.id}/minimal-change`);
    setData(r); setDiff(r.diff);
    toast(r.diff.count ? `Minimal-change update: ${r.diff.count} cell(s) changed${r.diff.scope ? " (" + r.diff.scope + ")" : ""}.`
                        : "Roster already satisfies the current inputs – nothing needed to change.", "info");
  });
  const publish = () => run("pub", async () => {
    try {
      const r = await api.post(`/api/rosters/${data.roster.id}/publish`, {});
      setData(r); toast(`Published as version ${r.roster.version}.`);
    } catch (e) {
      if (e.status !== 409) throw e;
      const note = prompt(`${e.message}\n\nOVERRIDE: type a justification (recorded with your name "${localStorage.getItem("roster_actor") || "Operations Manager"}" in the audit log), or cancel to keep the roster as draft:`);
      if (note && note.trim().length >= 5) {
        const r = await api.post(`/api/rosters/${data.roster.id}/publish`, { force: true, note });
        setData(r); toast(`Published as version ${r.roster.version} WITH OVERRIDE.`, "info");
      }
    }
  });
  const doCompare = () => run("cmp", async () => setCompare(await api.post("/api/rosters/compare", { year, month: mo })));
  const adopt = (p) => run("adopt", async () => {
    const r = await api.post("/api/rosters/adopt", { year, month: mo, label: p.label, grid: p.grid });
    setData(r); setCompare(null); setDiff(r.diff); setMissing(false);
    toast(`Plan “${p.label}” saved – ${r.diff.count} cell(s) changed. ${statusLine(r)}`);
  });
  const openVersions = () => run("ver", async () => setVersions(await api.get(`/api/rosters/${data.roster.id}/versions`)));

  const E = useMemo(() => Object.fromEntries(ref_.employees.map((e) => [e.id, e])), [ref_]);
  const B = useMemo(() => Object.fromEntries(ref_.brands.map((b) => [b.id, b])), [ref_]);
  const P = useMemo(() => Object.fromEntries(ref_.processes.map((p) => [p.id, p])), [ref_]);
  const empProcs = useMemo(() => {
    const m = {};
    ref_.assignments.forEach((a) => { (m[a.employee_id] ||= []).push(a); });
    return m;
  }, [ref_]);
  const procLabel = (p) => `${B[p.brand_id]?.name} · ${p.name}`;
  const subOf = (e) => (empProcs[e.id] || []).map((a) => procLabel(P[a.process_id] || { brand_id: 0, name: "?" }) + (a.role === "BACKUP" ? " (backup)" : "")).join("; ") || (E[e.id]?.notes || "—");

  useEffect(() => {
    const first = { pod: ref_.pods[0]?.id, brand: ref_.brands[0]?.id, process: ref_.processes[0]?.id, employee: ref_.employees[0]?.id }[view];
    setScope(first ?? null);
  }, [view, ref_]);

  if (missing) return (
    <div className="card mx-4 mt-8 max-w-xl p-8 text-center sm:mx-auto">
      <h2 className="text-lg font-semibold">No roster for {MONTHS[mo - 1]} {year}</h2>
      <p className="mt-1 text-sm text-slate-500">Generate one from the current employees, calendars, leaves and coverage rules in the database.</p>
      <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
        <MonthPicker month={month} setMonth={setMonth} />
        <button className="btn btn-primary" onClick={() => generate(true)} disabled={!!busy}>{busy ? <><Spinner /> Solving…</> : "Generate roster"}</button>
      </div>
      {err && <div className="mt-3 text-sm text-red-600">{err}</div>}
    </div>
  );
  if (!data) return <div className="flex items-center gap-2 p-8 text-sm text-slate-500">{err || <><Spinner /> Loading roster…</>}</div>;

  const { days, grid, locked, issues, coverage, summary, roster } = data;
  const leavesMap = Object.fromEntries(data.leaves.map((l) => [`${l.employee_id}|${l.date}`, l.status]));
  const today = todayIso();
  const cardDay = days.find((d) => d.date === today) || days[0];
  const workingToday = ref_.employees.filter((e) => e.is_active && grid[e.id]?.[cardDay.date] === "WORK").length;

  let rows = [], extra = [], scopedIssues = issues, title = "";
  const covRow = (pid) => ({
    label: `${P[pid] ? procLabel(P[pid]) : pid} — covered / required`,
    cells: Object.fromEntries(Object.entries(coverage[pid] || {}).map(([d, c]) => [d, { text: `${c.covered}/${c.required}`, bad: c.covered < c.required }])),
  });
  const empRow = (e) => ({ id: e.id, label: e.name, sub: subOf(e) });
  const empsOfProc = (pid) => ref_.assignments.filter((a) => a.process_id === pid).map((a) => E[a.employee_id]).filter(Boolean);

  if (view === "company") {
    ref_.pods.forEach((pod) => {
      const lead = E[pod.lead_id];
      rows.push({ header: `${pod.name}${lead ? ` · Lead: ${lead.name}` : ""}` });
      ref_.employees.filter((e) => e.pod_id === pod.id && e.is_active).forEach((e) => rows.push(empRow(e)));
    });
    const loose = ref_.employees.filter((e) => !e.pod_id && e.is_active);
    if (loose.length) { rows.push({ header: "No pod" }); loose.forEach((e) => rows.push(empRow(e))); }
    extra = [
      { label: "People working", cells: Object.fromEntries(days.map((d) => [d.date, { text: ref_.employees.filter((e) => grid[e.id]?.[d.date] === "WORK").length, bad: false }])) },
      { label: "Coverage gaps", cells: Object.fromEntries(days.map((d) => { const n = issues.filter((i) => i.date === d.date && (i.code === "NO_COVERAGE" || i.code === "UNDERSTAFFED")).length; return [d.date, { text: n, bad: n > 0 }]; })) },
    ];
    title = "Whole company";
  } else if (view === "pod") {
    const pod = ref_.pods.find((p) => p.id === Number(scope));
    if (pod) {
      const members = ref_.employees.filter((e) => e.pod_id === pod.id && e.is_active);
      rows = members.map(empRow);
      const brandIds = new Set(ref_.brands.filter((b) => b.pod_id === pod.id).map((b) => b.id));
      extra = ref_.processes.filter((p) => brandIds.has(p.brand_id)).map((p) => covRow(p.id));
      scopedIssues = issues.filter((i) => i.pod_id === pod.id || brandIds.has(i.brand_id));
      title = `${pod.name} · lead ${E[pod.lead_id]?.name || "—"}`;
    }
  } else if (view === "brand") {
    const procs = ref_.processes.filter((p) => p.brand_id === Number(scope));
    const ids = new Set(procs.flatMap((p) => empsOfProc(p.id).map((e) => e.id)));
    rows = [...ids].map((id) => empRow(E[id]));
    extra = procs.map((p) => covRow(p.id));
    scopedIssues = issues.filter((i) => i.brand_id === Number(scope));
    title = B[scope]?.name || "";
  } else if (view === "process") {
    rows = empsOfProc(Number(scope)).map(empRow);
    extra = [covRow(Number(scope))];
    scopedIssues = issues.filter((i) => i.process_id === Number(scope));
    title = P[scope] ? procLabel(P[scope]) : "";
  } else if (view === "employee") {
    scopedIssues = issues.filter((i) => i.employee_id === Number(scope) || i.details?.causes?.some((c) => c.employee_id === Number(scope)));
    title = E[scope]?.name || "";
  }

  const onCell = (empId, date) => setCell({ empId: Number(empId), date });
  const afterSave = async () => { setCell(null); await load(); };
  const solving = ["gen", "min", "cmp", "adopt"].includes(busy);

  return (
    <div className="space-y-3 p-3 sm:p-4">
      {/* summary cards */}
      <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-5">
        <Card label="Employees" value={data.totals.employees} sub={`${ref_.pods.length} pods`} />
        <Card label="Brands" value={data.totals.brands} sub={`${data.totals.processes} processes`} />
        <Card label={`Working ${cardDay.date === today ? "today" : "on " + fmtDate(cardDay.date)}`} value={workingToday} sub={`of ${data.totals.employees} employees`} />
        <Card label="Coverage" value={`${summary.coverage_pct}%`} sub={`${summary.covered_slots}/${summary.required_slots} slots · ${summary.uncovered_slots} uncovered`} tone={summary.uncovered_slots ? "bad" : "good"} />
        <Card label="Unresolved conflicts" value={summary.errors} sub={`${summary.warnings} warning(s)`} tone={summary.errors ? "bad" : "good"} />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <MonthPicker month={month} setMonth={setMonth} />
        <span className={`chip ${roster.status === "PUBLISHED" ? "bg-emerald-600 text-white" : "bg-slate-200 text-slate-700"}`}>{roster.status}{roster.version ? ` · v${roster.version}` : ""}</span>
        <span className={`chip ${STATUS_CHIP[roster.solver_status]}`} title={STATUS_HELP[roster.solver_status]}>{roster.solver_status}</span>
        <span className="chip bg-slate-100 text-slate-500" title="Raw CP-SAT solver status of the last generation / solve time">solver {roster.meta?.engine_status} · {roster.meta?.solve_seconds}s</span>
        <div className="flex flex-wrap items-center gap-2 lg:ml-auto">
          <select className="input !w-auto" value={profile} onChange={(e) => setProfile(e.target.value)} aria-label="Optimisation profile">
            {Object.entries(profiles).filter(([k]) => k !== "minimal_change").map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <label className="flex items-center gap-1 text-xs text-slate-600" title="Un-tick to also discard all manual (locked) edits when regenerating">
            <input type="checkbox" checked={keepLocks} onChange={(e) => setKeepLocks(e.target.checked)} /> keep {locked.length} 🔒
          </label>
          <button className="btn" disabled={!!busy} onClick={() => {
            if (!keepLocks && locked.length && !confirm(`Unlock and discard ${locked.length} manual edit(s) and regenerate?`)) return;
            generate(false);
          }}>{busy === "gen" ? <><Spinner /> Solving…</> : "↻ Regenerate"}</button>
          <button className="btn" disabled={!!busy} onClick={minimal} title="Fix only what the new inputs broke; everything else (incl. weekly offs and locks) stays">{busy === "min" ? <><Spinner /> Updating…</> : "↻ Minimal-change"}</button>
          <button className="btn" disabled={!!busy} onClick={doCompare}>{busy === "cmp" ? <><Spinner /> Comparing…</> : "⚖ Compare plans"}</button>
          <a className="btn" href={`${api.base}/api/rosters/${roster.id}/export.csv?layout=wide`} title="One row per employee, one column per day">⬇ CSV grid</a>
          <a className="btn" href={`${api.base}/api/rosters/${roster.id}/export.csv?layout=long`} title="One row per employee × brand × process × date">⬇ CSV detailed</a>
          {roster.version > 0 && <button className="btn" disabled={!!busy} onClick={openVersions}>History</button>}
          {roster.status === "PUBLISHED"
            ? <button className="btn" onClick={() => run("pub", async () => { setData(await api.post(`/api/rosters/${roster.id}/unpublish`)); toast("Moved back to draft.", "info"); })}>Unpublish</button>
            : <button className="btn btn-primary" disabled={!!busy} onClick={publish}>{busy === "pub" ? <Spinner /> : null} Publish…</button>}
        </div>
      </div>

      {solving && <div className="flex items-center gap-2 rounded border border-indigo-200 bg-indigo-50 p-2 text-sm text-indigo-800"><Spinner /> The constraint solver is working on the roster…</div>}
      {roster.stale && (
        <div className="flex flex-wrap items-center gap-2 rounded border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900">
          Configuration (leave, assignments, rules…) changed since this roster was last computed.
          <button className="btn btn-sm" onClick={minimal} disabled={!!busy}>Minimal-change update</button>
        </div>
      )}
      {roster.solver_status === "INFEASIBLE" && data.infeasible.length > 0 && (
        <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-900">
          <div className="font-semibold">INFEASIBLE – these mandatory requirements cannot be met with the current staffing and rules:</div>
          <ul className="mt-1 list-disc pl-5 text-xs">
            {data.infeasible.slice(0, 6).map((g, i) => <li key={i}><b>{g.title}</b>{g.dates.length ? ` (${g.dates.slice(0, 6).map(fmtDate).join(", ")}${g.dates.length > 6 ? "…" : ""})` : ""}: {g.reason}</li>)}
          </ul>
          <div className="mt-1 text-xs">Use <b>Find resolutions</b> on a conflict, or <b>Handle a change</b>.</div>
        </div>
      )}
      {err && <div className="rounded border border-red-300 bg-red-50 p-2 text-sm text-red-700">{err}</div>}
      {roster.meta?.notes?.length > 0 && <div className="rounded border border-amber-300 bg-amber-50 p-2 text-xs">{roster.meta.notes.join(" ")}</div>}

      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex flex-wrap overflow-hidden rounded-md border border-slate-300 bg-white">
          {VIEWS.map(([k, l]) => (
            <button key={k} onClick={() => setView(k)} className={`px-3 py-1.5 text-sm ${view === k ? "bg-indigo-600 text-white" : "hover:bg-slate-50"}`}>{l}</button>
          ))}
        </div>
        {view !== "company" && (
          <select className="input !w-auto min-w-[200px]" value={scope ?? ""} onChange={(e) => setScope(e.target.value)} aria-label="Scope">
            {view === "pod" && ref_.pods.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            {view === "brand" && ref_.brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            {view === "process" && ref_.processes.map((p) => <option key={p.id} value={p.id}>{procLabel(p)}</option>)}
            {view === "employee" && ref_.employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </select>
        )}
        <span className="text-sm font-semibold text-slate-700">{title}</span>
      </div>
      <Legend />

      <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_410px]">
        <div className="min-w-0">
          {view === "employee"
            ? <EmployeeView e={E[scope]} data={data} procs={(empProcs[scope] || []).map((a) => ({ ...a, label: procLabel(P[a.process_id] || { brand_id: 0, name: "?" }) }))} onCell={onCell} />
            : <Grid days={days} rows={rows} grid={grid} locked={locked} extra={extra} onCell={onCell} leaves={leavesMap} />}
        </div>
        <IssuesPanel issues={scopedIssues} rosterId={roster.id} onChanged={load} categories={data.categories} />
      </div>

      {cell && E[cell.empId] && (
        <CellEditor rosterId={roster.id} employee={E[cell.empId]} date={cell.date}
          current={grid[cell.empId]?.[cell.date] || "OFF"} locked={locked.some(([e, d]) => e === cell.empId && d === cell.date)}
          onClose={() => setCell(null)} onSaved={afterSave} />
      )}
      {compare && <CompareModal res={compare} busy={busy === "adopt"} onClose={() => setCompare(null)} onAdopt={adopt} />}
      {diff && <DiffModal diff={diff} onClose={() => setDiff(null)} />}
      {versions && <VersionsModal rows={versions} onClose={() => setVersions(null)} />}
    </div>
  );
}

function Card({ label, value, sub, tone }) {
  const t = tone === "bad" ? "border-red-300 bg-red-50" : tone === "good" ? "border-emerald-200 bg-emerald-50/50" : "bg-white";
  return (
    <div className={`card px-3 py-2 ${t}`}>
      <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`text-2xl font-bold ${tone === "bad" ? "text-red-700" : "text-slate-800"}`}>{value}</div>
      <div className="truncate text-xs text-slate-500" title={sub}>{sub}</div>
    </div>
  );
}

function Modal({ title, onClose, children, wide }) {
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-auto bg-black/40 p-3 sm:p-6" onClick={onClose} role="dialog" aria-modal="true">
      <div className={`card w-full ${wide ? "max-w-5xl" : "max-w-2xl"} p-4`} onClick={(e) => e.stopPropagation()}>
        <div className="mb-3 flex items-start justify-between gap-3"><b>{title}</b><button className="text-slate-400 hover:text-slate-700" onClick={onClose} aria-label="Close">✕</button></div>
        {children}
      </div>
    </div>
  );
}

function MonthPicker({ month, setMonth }) {
  return (
    <div className="inline-flex items-center gap-1">
      <button className="btn btn-sm" aria-label="Previous month" onClick={() => setMonth(month.month === 1 ? { year: month.year - 1, month: 12 } : { ...month, month: month.month - 1 })}>‹</button>
      <input type="month" className="input !w-auto" value={`${month.year}-${pad(month.month)}`}
        onChange={(e) => { const [y, m] = e.target.value.split("-").map(Number); if (y && m) setMonth({ year: y, month: m }); }} />
      <button className="btn btn-sm" aria-label="Next month" onClick={() => setMonth(month.month === 12 ? { year: month.year + 1, month: 1 } : { ...month, month: month.month + 1 })}>›</button>
    </div>
  );
}

function EmployeeView({ e, data, procs, onCell }) {
  if (!e) return null;
  const first = new Date(data.days[0].date + "T00:00:00");
  const offset = (first.getDay() + 6) % 7;
  const cells = [...Array(offset).fill(null), ...data.days];
  const st = data.stats[e.id] || {};
  const lockedSet = new Set(data.locked.map(([a, d]) => `${a}|${d}`));
  return (
    <div className="card p-3">
      <div className="mb-2 flex flex-wrap gap-2 text-xs">
        {Object.entries(STATUS).map(([k, v]) => <span key={k} className={`inline-flex rounded px-2 py-0.5 font-medium ${v.cls}`}>{st[k] ?? 0} {v.label.toLowerCase()}</span>)}
        <span className="chip bg-rose-100 text-rose-800">{st.special_worked} Sundays/holidays worked</span>
      </div>
      <div className="mb-3 text-xs text-slate-600">
        {procs.map((p) => <div key={p.id}>• {p.label} <span className="text-slate-400">({p.role.toLowerCase()}, {p.allocation_pct}%)</span></div>)}
        {e.fixed_off_weekday != null && <div>• Fixed weekly off: <b>{WEEKDAYS[e.fixed_off_weekday]}</b></div>}
        {e.preferred_off_weekdays?.length > 0 && <div>• Preferred off: {e.preferred_off_weekdays.map((x) => WEEKDAYS[x]).join(", ")}</div>}
      </div>
      <div className="grid grid-cols-7 gap-1 text-center text-xs">
        {WEEKDAYS.map((w) => <div key={w} className="font-semibold text-slate-500">{w}</div>)}
        {cells.map((d, i) => d ? (() => {
          const s = data.grid[e.id]?.[d.date] || "OFF"; const v = STATUS[s];
          const lk = lockedSet.has(`${e.id}|${d.date}`);
          return (
            <button key={d.date} onClick={() => onCell(e.id, d.date)} title={`${fmtDate(d.date)} · ${v.label}${d.holiday ? " · " + d.holiday : ""}${lk ? " · locked" : ""}`}
              className={`relative rounded p-1.5 ${v.cls} hover:brightness-95 ${lk ? "outline outline-2 -outline-offset-2 outline-indigo-600" : ""}`}>
              <div className="text-[10px] opacity-70">{Number(d.date.slice(8))}{d.holiday ? " 🎉" : ""}</div>
              <div className="font-bold">{v.code}</div>
              {lk && <span className="absolute right-0.5 top-0.5 text-[9px]">🔒</span>}
            </button>
          );
        })() : <div key={"b" + i} />)}
      </div>
    </div>
  );
}

function DiffModal({ diff, onClose }) {
  const titles = { regenerate: "Roster regenerated", minimal: "Minimal-change update", adopt: "Plan saved" };
  const by = {};
  diff.changes.forEach((c) => { (by[c.employee] ||= []).push(c); });
  return (
    <Modal title={`${titles[diff.kind] || "Roster updated"} – ${diff.count} cell(s) changed`} onClose={onClose}>
      {diff.kind === "minimal" && (
        <div className="mb-2 rounded bg-slate-50 p-2 text-xs text-slate-700">
          {diff.scope ? <>Only <b>{diff.scope_employees}</b> employee(s) were re-solved ({diff.scope}); everyone else, all their weekly offs and all manual locks were frozen.</> : "Nothing needed re-solving."}
          {diff.forced > 0 && <> {diff.forced} cell(s) were switched to leave because of newly approved leave.</>}
        </div>
      )}
      {diff.count === 0 && <div className="text-sm text-slate-600">No assignment changed – the current roster already satisfies the inputs.</div>}
      <div className="max-h-[55vh] overflow-auto text-xs">
        {Object.entries(by).map(([name, list]) => (
          <div key={name} className="border-b py-1.5">
            <div className="font-semibold">{name} <span className="font-normal text-slate-400">({list.length})</span></div>
            <div className="mt-0.5 flex flex-wrap gap-1">
              {list.slice(0, 40).map((c, i) => (
                <span key={i} className="rounded border bg-white px-1.5 py-0.5">
                  {fmtDate(c.date)}: <span className="text-slate-500">{c.from ? STATUS[c.from]?.code : "new"}</span> → <b>{STATUS[c.to]?.code}</b>
                </span>
              ))}
              {list.length > 40 && <span className="text-slate-400">+{list.length - 40} more</span>}
            </div>
          </div>
        ))}
        {diff.count > diff.changes.length && <div className="pt-2 text-slate-400">Showing the first {diff.changes.length} changes.</div>}
      </div>
      <div className="mt-3 text-right"><button className="btn btn-primary" onClick={onClose}>Close</button></div>
    </Modal>
  );
}

function CompareModal({ res, onClose, onAdopt, busy }) {
  const plans = res.plans;
  const best = (key, low = true) => { const v = plans.map((p) => (key.split(".").reduce((o, k) => o[k], p))); return low ? Math.min(...v) : Math.max(...v); };
  const hi = (p, key, low = true) => (key.split(".").reduce((o, k) => o[k], p) === best(key, low) ? "bg-emerald-50 font-semibold text-emerald-800" : "");
  const maxOff = Math.max(1, ...plans.flatMap((p) => p.weekly_off_by_weekday));
  return (
    <Modal title="Compare alternative roster plans" onClose={onClose} wide>
      <p className="mb-2 text-xs text-slate-500">Every plan is solved from the live database and scored by the same validator. Nothing is saved until you select one. {res.locks_respected > 0 && `${res.locks_respected} manual lock(s) are respected in every plan.`} Best value per row is highlighted.</p>
      <div className="overflow-auto">
        <table className="w-full min-w-[720px] border-collapse text-sm">
          <thead><tr className="text-left text-xs text-slate-500">
            <th className="p-2">Metric</th>{plans.map((p) => <th key={p.profile} className="p-2">{p.label}</th>)}
          </tr></thead>
          <tbody>
            <tr className="border-t"><td className="p-2">Status</td>{plans.map((p) => <td key={p.profile} className="p-2"><span className={`chip ${STATUS_CHIP[p.status]}`}>{p.status}</span></td>)}</tr>
            <Row label="Coverage %" plans={plans} get={(p) => `${p.coverage_pct}%`} cls={(p) => hi(p, "coverage_pct", false)} />
            <Row label="Uncovered slots" plans={plans} get={(p) => `${p.uncovered_slots} / ${p.required_slots}`} cls={(p) => hi(p, "uncovered_slots")} />
            <Row label="Scheduling conflicts (errors)" plans={plans} get={(p) => p.conflicts} cls={(p) => hi(p, "conflicts")} />
            <Row label="Preference violations (days)" plans={plans} get={(p) => p.preference_violations} cls={(p) => hi(p, "preference_violations")} />
            <Row label="Workload min / avg / max days" plans={plans} get={(p) => `${p.workload.min} / ${p.workload.avg} / ${p.workload.max}`} cls={(p) => hi(p, "workload.stdev")} />
            <Row label="Workload std-dev (lower = fairer)" plans={plans} get={(p) => p.workload.stdev} cls={(p) => hi(p, "workload.stdev")} />
            <Row label="Sunday/holiday work: max · spread" plans={plans} get={(p) => `${p.sunday_holiday_max} · ${p.sunday_holiday_spread}`} cls={(p) => hi(p, "sunday_holiday_spread")} />
            <Row label="Weekly offs per employee (min–max)" plans={plans} get={(p) => `${p.offs_per_employee.min}–${p.offs_per_employee.max}`} cls={() => ""} />
            <tr className="border-t align-top"><td className="p-2">Weekly-off distribution<div className="text-[10px] text-slate-400">offs by weekday (flatter = fairer)</div></td>
              {plans.map((p) => (
                <td key={p.profile} className="p-2">
                  <div className="flex h-12 items-end gap-0.5">
                    {p.weekly_off_by_weekday.map((n, i) => <div key={i} title={`${res.weekdays[i]}: ${n} off`} className="w-4 rounded-t bg-indigo-400" style={{ height: `${Math.max(4, (n / maxOff) * 48)}px` }} />)}
                  </div>
                  <div className="flex gap-0.5 text-[9px] text-slate-500">{res.weekdays.map((w) => <span key={w} className="w-4 text-center">{w[0]}</span>)}</div>
                  <div className="text-[10px] text-slate-400">peak day: {p.weekly_off_peak_day}</div>
                </td>))}
            </tr>
            <tr className="border-t"><td className="p-2" />{plans.map((p) => (
              <td key={p.profile} className="p-2">
                {p.profile === "current" ? <span className="text-xs text-slate-400">saved roster</span>
                  : <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => onAdopt(p)}>{busy ? <Spinner /> : null} Select this plan</button>}
              </td>))}</tr>
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-slate-500">Coverage always has the highest priority in every plan; plans differ in how they trade employee preferences against fair Sunday/holiday sharing and weekly-off spread.</p>
    </Modal>
  );
}
const Row = ({ label, plans, get, cls }) => (
  <tr className="border-t"><td className="p-2">{label}</td>{plans.map((p) => <td key={p.profile} className={`p-2 ${cls(p)}`}>{get(p)}</td>)}</tr>
);

function VersionsModal({ rows, onClose }) {
  return (
    <Modal title="Published versions" onClose={onClose}>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th>Version</th><th>Published</th><th>By</th><th>Errors</th><th>Coverage</th><th>Note</th></tr></thead>
        <tbody>{rows.map((v) => (
          <tr key={v.version} className="border-t align-top">
            <td className="py-1.5 font-semibold">v{v.version}{v.override && <span className="chip ml-1 bg-red-100 text-red-700">override</span>}</td>
            <td>{new Date(v.published_at).toLocaleString()}</td><td>{v.published_by}</td><td>{v.errors}</td><td>{v.coverage_pct}%</td><td className="text-xs text-slate-600">{v.note || "—"}</td>
          </tr>))}</tbody>
      </table>
    </Modal>
  );
}