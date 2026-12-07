import { STATUS, fmtDate, todayIso } from "../util.js";

/**
 * Roster grid. rows: [{id, label, sub, header?}]; extra: [{label, cells: {iso: {text, bad}}}]
 * Employee column and date header stay visible while scrolling in both directions.
 */
export default function Grid({ days, rows, grid, locked, onCell, extra = [], leaves = {} }) {
  const lockedSet = new Set(locked.map(([e, d]) => `${e}|${d}`));
  const today = todayIso();
  return (
    <div className="card overflow-auto" style={{ maxHeight: "68vh" }} tabIndex={0} aria-label="Monthly roster grid">
      <table className="border-separate border-spacing-0 text-[11px]">
        <thead>
          <tr>
            <th className="sticky left-0 top-0 z-30 min-w-[170px] border-b border-r bg-slate-100 px-2 py-1 text-left text-xs shadow-[2px_0_0_0_rgba(0,0,0,0.04)] sm:min-w-[200px]">Employee</th>
            {days.map((d) => (
              <th key={d.date} title={`${fmtDate(d.date)}${d.holiday ? " · " + d.holiday : ""}`}
                className={`sticky top-0 z-20 min-w-[34px] border-b px-0.5 py-1 text-center font-medium ${d.date === today ? "bg-indigo-200" : d.holiday ? "bg-amber-200" : d.weekday === 6 ? "bg-rose-100" : d.weekday === 5 ? "bg-rose-50" : "bg-slate-100"}`}>
                <div>{d.date.slice(8)}</div>
                <div className="text-[9px] font-normal text-slate-500">{d.label}</div>
              </th>
            ))}
            <th className="sticky top-0 z-20 border-b bg-slate-100 px-2">Days</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) =>
            r.header ? (
              <tr key={"h" + r.header}>
                <td colSpan={days.length + 2} className="sticky left-0 border-b bg-slate-200/70 px-2 py-1 text-xs font-semibold text-slate-700">{r.header}</td>
              </tr>
            ) : (
              <tr key={r.id} className="group">
                <td className="sticky left-0 z-10 border-b border-r bg-white px-2 py-1 shadow-[2px_0_0_0_rgba(0,0,0,0.04)] group-hover:bg-slate-50">
                  <div className="font-medium text-slate-800" title={r.label}>{r.label}</div>
                  {r.sub && <div className="max-w-[160px] truncate text-[10px] text-slate-500 sm:max-w-[190px]" title={r.sub}>{r.sub}</div>}
                </td>
                {days.map((d) => {
                  const s = grid[r.id]?.[d.date] || "OFF";
                  const st = STATUS[s];
                  const lk = lockedSet.has(`${r.id}|${d.date}`);
                  const pend = leaves[`${r.id}|${d.date}`] === "PENDING";
                  return (
                    <td key={d.date} onClick={() => onCell(r.id, d.date)}
                      title={`${r.label} · ${fmtDate(d.date)} · ${st.label}${lk ? " · manually locked" : ""}${pend ? " · pending leave request" : ""}`}
                      className={`relative cursor-pointer border-b border-white p-0 text-center font-semibold ${st.cls} hover:brightness-95 ${lk ? "outline outline-2 -outline-offset-2 outline-indigo-600" : ""} ${d.date === today ? "shadow-[inset_0_0_0_1px_rgba(79,70,229,0.5)]" : ""}`}>
                      <div className="flex h-7 items-center justify-center">{st.code}</div>
                      {lk && <span className="absolute right-0 top-0 text-[8px] leading-none" aria-label="locked">🔒</span>}
                      {pend && <span className="absolute bottom-0.5 right-0.5 text-[9px] font-bold text-orange-600">?</span>}
                    </td>
                  );
                })}
                <td className="border-b px-2 text-center font-semibold">{days.filter((d) => grid[r.id]?.[d.date] === "WORK").length}</td>
              </tr>
            )
          )}
          {extra.map((x) => (
            <tr key={x.label} className="bg-slate-50">
              <td className="sticky left-0 z-10 border-b border-r bg-slate-100 px-2 py-1 text-xs font-semibold shadow-[2px_0_0_0_rgba(0,0,0,0.04)]" title={x.label}>
                <div className="max-w-[190px] truncate">{x.label}</div>
              </td>
              {days.map((d) => {
                const c = x.cells[d.date];
                return (
                  <td key={d.date} title={c ? `${x.label}: ${c.text}${c.bad ? " – GAP" : ""}` : `${x.label}: not required`}
                    className={`border-b border-white text-center text-[10px] font-semibold ${!c ? "text-slate-300" : c.bad ? "bg-red-500 text-white" : "bg-emerald-50 text-emerald-700"}`}>
                    <div className="flex h-6 items-center justify-center">{c ? c.text : "·"}</div>
                  </td>
                );
              })}
              <td className="border-b" />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
      {Object.entries(STATUS).map(([k, v]) => (
        <span key={k} className={`inline-flex items-center rounded px-2 py-0.5 font-medium ${v.cls}`}>{v.code} · {v.label}</span>
      ))}
      <span className="chip bg-red-500 text-white">gap = covered/required</span>
      <span className="inline-flex items-center gap-1"><span className="inline-block h-3.5 w-5 rounded-sm outline outline-2 -outline-offset-2 outline-indigo-600" /> 🔒 manual (locked)</span>
      <span className="inline-flex items-center gap-1"><b className="text-orange-600">?</b> pending leave</span>
    </div>
  );
}