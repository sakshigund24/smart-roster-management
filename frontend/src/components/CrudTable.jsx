import { useState } from "react";
import { api } from "../api.js";
import { WEEKDAYS } from "../util.js";

/**
 * Generic add / edit / delete table driven by a field spec, so new entity types need no new UI code.
 * field: {key, label, type: text|number|bool|select|date|weekdays|weekday|time, options?: [[value,label]], show?:false}
 */
export default function CrudTable({ title, path, fields, rows, onChanged, hint, defaults = {}, filter }) {
  const [edit, setEdit] = useState(null);       // null | {} (new) | row
  const [form, setForm] = useState({});
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");

  const open = (row) => { setErr(""); setEdit(row || {}); setForm(row ? { ...row } : { ...defaults }); };
  const save = async () => {
    setErr("");
    const body = {};
    fields.forEach((f) => {
      let v = form[f.key];
      if (f.type === "number") v = v === "" || v == null ? null : Number(v);
      if (["select", "weekday"].includes(f.type) && f.numeric !== false) v = v === "" || v == null ? null : (isNaN(Number(v)) ? v : Number(v));
      if (f.type === "date" && !v) v = null;
      body[f.key] = v === undefined ? (f.type === "weekdays" ? [] : f.type === "bool" ? false : null) : v;
    });
    try {
      if (edit.id) await api.patch(`${path}/${edit.id}`, body); else await api.post(path, body);
      setEdit(null); await onChanged();
    } catch (e) { setErr(e.message); }
  };
  const del = async (r) => {
    if (!confirm("Delete this record? Related assignments / leaves / roster entries are removed too.")) return;
    try { await api.del(`${path}/${r.id}`); await onChanged(); } catch (e) { alert(e.message); }
  };
  const cell = (f, r) => {
    const v = r[f.key];
    if (f.type === "bool") return v ? "✓" : "–";
    if (f.type === "weekdays") return (v || []).map((x) => WEEKDAYS[x]).join(", ") || "–";
    if (f.type === "weekday") return v == null ? "–" : WEEKDAYS[v];
    if (f.type === "select") return f.options.find(([ov]) => String(ov) === String(v))?.[1] ?? (v ?? "–");
    return v ?? "–";
  };
  const list = rows.filter((r) => (!filter || filter(r)) && (!q || JSON.stringify(Object.values(r)).toLowerCase().includes(q.toLowerCase())));
  const visible = fields.filter((f) => f.show !== false);

  return (
    <div className="card">
      <div className="flex flex-wrap items-center gap-2 border-b p-3">
        <b>{title}</b><span className="text-xs text-slate-400">{list.length} records</span>
        <input className="input !w-48" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn btn-primary ml-auto" onClick={() => open(null)}>+ Add</button>
      </div>
      {hint && <div className="border-b bg-slate-50 p-2 text-xs text-slate-500">{hint}</div>}
      <div className="max-h-[60vh] overflow-auto">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-slate-100 text-left text-xs text-slate-500">
            <tr>{visible.map((f) => <th key={f.key} className="px-3 py-2">{f.label}</th>)}<th /></tr>
          </thead>
          <tbody>
            {list.map((r) => (
              <tr key={r.id} className="border-t hover:bg-slate-50">
                {visible.map((f) => <td key={f.key} className="px-3 py-1.5">{cell(f, r)}</td>)}
                <td className="whitespace-nowrap px-3 text-right">
                  <button className="btn btn-sm" onClick={() => open(r)}>Edit</button>{" "}
                  <button className="btn btn-sm text-red-600" onClick={() => del(r)}>Delete</button>
                </td>
              </tr>))}
          </tbody>
        </table>
      </div>

      {edit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={() => setEdit(null)}>
          <div className="card max-h-[90vh] w-full max-w-lg overflow-auto p-4" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 font-semibold">{edit.id ? "Edit" : "Add"} · {title}</div>
            <div className="grid grid-cols-2 gap-3">
              {fields.map((f) => (
                <div key={f.key} className={["weekdays", "text"].includes(f.type) && f.wide ? "col-span-2" : f.type === "weekdays" ? "col-span-2" : ""}>
                  <label className="label">{f.label}</label>
                  {f.type === "bool" ? (
                    <input type="checkbox" checked={!!form[f.key]} onChange={(e) => setForm({ ...form, [f.key]: e.target.checked })} />
                  ) : f.type === "weekdays" ? (
                    <div className="flex flex-wrap gap-1">{WEEKDAYS.map((w, i) => {
                      const on = (form[f.key] || []).includes(i);
                      return <button type="button" key={w} className={`chip border ${on ? "bg-indigo-600 text-white" : "bg-white"}`}
                        onClick={() => setForm({ ...form, [f.key]: on ? form[f.key].filter((x) => x !== i) : [...(form[f.key] || []), i] })}>{w}</button>;
                    })}</div>
                  ) : f.type === "weekday" || f.type === "select" ? (
                    <select className="input" value={form[f.key] ?? ""} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}>
                      <option value="">{f.type === "weekday" ? "— none —" : "— select —"}</option>
                      {(f.type === "weekday" ? WEEKDAYS.map((w, i) => [i, w]) : f.options).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  ) : (
                    <input className="input" type={f.type === "number" ? "number" : f.type === "date" ? "date" : "text"}
                      placeholder={f.type === "time" ? "HH:MM" : ""} value={form[f.key] ?? ""} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                  )}
                </div>))}
            </div>
            {err && <div className="mt-3 rounded bg-red-50 p-2 text-sm text-red-700">{err}</div>}
            <div className="mt-4 flex justify-end gap-2">
              <button className="btn" onClick={() => setEdit(null)}>Cancel</button>
              <button className="btn btn-primary" onClick={save}>Save</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
