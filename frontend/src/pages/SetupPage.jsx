import { useEffect, useState } from "react";
import { api } from "../api.js";
import CrudTable from "../components/CrudTable.jsx";
import { useToast } from "../components/Toast.jsx";

function BulkBrandAssign({ ref_, onDone }) {
  const toast = useToast();
  const [f, setF] = useState({ employee_id: "", brand_id: "", role: "PRIMARY" });
  const go = async () => {
    try {
      const r = await api.post("/api/assignments/bulk-brand", { employee_id: Number(f.employee_id), brand_id: Number(f.brand_id), role: f.role, allocation_pct: 100 });
      toast(`Assigned to ${r.length} process(es) of the brand.`); onDone();
    } catch (e) { toast(e.message, "error"); }
  };
  return (
    <div className="card flex flex-wrap items-end gap-2 p-3">
      <div className="text-sm font-semibold w-full">Assign an employee to a whole brand (all its processes)</div>
      <select className="input !w-52" value={f.employee_id} onChange={(e) => setF({ ...f, employee_id: e.target.value })}><option value="">Employee…</option>{ref_.employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}</select>
      <select className="input !w-52" value={f.brand_id} onChange={(e) => setF({ ...f, brand_id: e.target.value })}><option value="">Brand…</option>{ref_.brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
      <select className="input !w-32" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}><option>PRIMARY</option><option>BACKUP</option></select>
      <button className="btn btn-primary" disabled={!f.employee_id || !f.brand_id} onClick={go}>Assign</button>
    </div>
  );
}

export default function SetupPage({ ref_, reload, month }) {
  const [tab, setTab] = useState("employees");
  const [holidays, setHolidays] = useState([]);
  const [leaves, setLeaves] = useState([]);
  const refresh = async () => {
    await reload();
    setHolidays(await api.get("/api/holidays"));
    setLeaves(await api.get("/api/leaves"));
  };
  useEffect(() => { refresh(); }, []);

  const opt = (arr, label = (x) => x.name) => arr.map((x) => [x.id, label(x)]);
  const podOpts = opt(ref_.pods);
  const empOpts = opt(ref_.employees);
  const brandName = (id) => ref_.brands.find((b) => b.id === id)?.name || "?";
  const procOpts = opt(ref_.processes, (p) => `${brandName(p.brand_id)} · ${p.name}`);
  const calOpts = Object.entries(ref_.calendar_types);
  const empName = (id) => ref_.employees.find((e) => e.id === id)?.name || id;
  const sorted = (rows, key) => [...rows].sort((a, b) => String(a[key]).localeCompare(String(b[key])));

  const tabs = {
    employees: <CrudTable title="Employees" path="/api/employees" rows={ref_.employees} onChanged={refresh}
      hint="Per-person rules: weekly offs owed, max consecutive days, a FIXED weekly-off weekday (hard rule), PREFERRED off weekdays (soft), how many brands they can serve per day, availability window."
      defaults={{ weekly_offs: 1, max_consecutive_days: 6, max_concurrent_brands: 2, is_active: true, shift_start: "09:00", shift_end: "21:00", preferred_off_weekdays: [] }}
      fields={[{ key: "name", label: "Name" }, { key: "pod_id", label: "Pod", type: "select", options: podOpts },
        { key: "weekly_offs", label: "Weekly offs", type: "number" }, { key: "max_consecutive_days", label: "Max consecutive days", type: "number" },
        { key: "fixed_off_weekday", label: "Fixed weekly off (hard)", type: "weekday" }, { key: "preferred_off_weekdays", label: "Preferred off days (soft)", type: "weekdays" },
        { key: "max_concurrent_brands", label: "Brands / day", type: "number" }, { key: "shift_start", label: "Available from", type: "time" },
        { key: "shift_end", label: "Available until", type: "time" }, { key: "email", label: "Email", show: false }, { key: "is_active", label: "Active", type: "bool" }, { key: "notes", label: "Notes", show: false }]} />,
    pods: <CrudTable title="Pods" path="/api/pods" rows={ref_.pods} onChanged={refresh}
      fields={[{ key: "name", label: "Pod" }, { key: "lead_id", label: "Pod lead", type: "select", options: empOpts }]} />,
    brands: <CrudTable title="Brands" path="/api/brands" rows={ref_.brands} onChanged={refresh}
      fields={[{ key: "name", label: "Brand" }, { key: "pod_id", label: "Owning pod", type: "select", options: podOpts }, { key: "is_active", label: "Active", type: "bool" }]}
      defaults={{ is_active: true }} />,
    processes: <CrudTable title="Processes & operating calendars" path="/api/processes" rows={ref_.processes} onChanged={refresh}
      hint="The operating calendar is the CLIENT's requirement (which days the process must be covered) — separate from any employee's own schedule. min_coverage = people needed on every operating day; add day-specific rules under 'Coverage rules'."
      defaults={{ calendar_type: "DAILY_EXCEPT_HOLIDAYS", min_coverage: 1, shift_start: "09:00", shift_end: "18:00", is_active: true, operating_weekdays: [], operates_on_holidays: false }}
      fields={[{ key: "brand_id", label: "Brand", type: "select", options: opt(ref_.brands) }, { key: "name", label: "Process" },
        { key: "calendar_type", label: "Operating calendar", type: "select", options: calOpts, numeric: false }, { key: "operating_weekdays", label: "Custom weekdays (CUSTOM only)", type: "weekdays", show: false },
        { key: "operates_on_holidays", label: "Operates on holidays (CUSTOM only)", type: "bool", show: false },
        { key: "min_coverage", label: "Min coverage", type: "number" }, { key: "shift_start", label: "Shift start", type: "time" }, { key: "shift_end", label: "Shift end", type: "time" }, { key: "is_active", label: "Active", type: "bool" }]} />,
    assignments: <CrudTable title="Resource allocations" path="/api/assignments" rows={ref_.assignments} onChanged={refresh}
      hint="PRIMARY = dedicated resource. BACKUP = floater who covers when the primary is off (counted for coverage, preferred last). An employee can be assigned to many processes and brands."
      defaults={{ role: "PRIMARY", allocation_pct: 100 }}
      fields={[{ key: "employee_id", label: "Employee", type: "select", options: empOpts }, { key: "process_id", label: "Process", type: "select", options: procOpts },
        { key: "role", label: "Role", type: "select", options: [["PRIMARY", "PRIMARY"], ["BACKUP", "BACKUP"]], numeric: false }, { key: "allocation_pct", label: "Allocation %", type: "number" }]} />,
    coverage: <CrudTable title="Coverage rules (min staffing on specific days)" path="/api/coverage-overrides" rows={ref_.overrides} onChanged={refresh}
      hint="Set EITHER a weekday (e.g. 2 people every Monday) OR a specific date (e.g. 3 people on a sale day). Date beats weekday beats the process default."
      defaults={{ min_staff: 2 }}
      fields={[{ key: "process_id", label: "Process", type: "select", options: procOpts }, { key: "weekday", label: "Weekday", type: "weekday" },
        { key: "on_date", label: "Specific date", type: "date" }, { key: "min_staff", label: "Min staff", type: "number" }, { key: "note", label: "Note" }]} />,
    holidays: <CrudTable title="Public holidays" path="/api/holidays" rows={sorted(holidays, "date")} onChanged={refresh}
      fields={[{ key: "date", label: "Date", type: "date" }, { key: "name", label: "Holiday" }]} />,
    leaves: <CrudTable title="Leaves, comp-offs & requests" path="/api/leaves" rows={sorted(leaves, "date")} onChanged={refresh}
      hint="APPROVED leave/comp-off is a hard constraint. PENDING is treated as a soft preference until approved. After changes, open the Roster tab and use the 'Re-solve with minimal changes' banner."
      defaults={{ type: "LEAVE", status: "APPROVED" }}
      fields={[{ key: "employee_id", label: "Employee", type: "select", options: empOpts }, { key: "date", label: "Date", type: "date" },
        { key: "type", label: "Type", type: "select", numeric: false, options: [["LEAVE", "Planned leave"], ["COMP_OFF", "Comp-off"], ["SICK", "Sick"]] },
        { key: "status", label: "Status", type: "select", numeric: false, options: [["APPROVED", "Approved"], ["PENDING", "Pending"], ["REJECTED", "Rejected"]] }, { key: "reason", label: "Reason" }]}
      filter={(r) => r.date.startsWith(`${month.year}-${String(month.month).padStart(2, "0")}`)} />,
  };
  const names = { employees: "Employees", pods: "Pods", brands: "Brands", processes: "Processes & calendars", assignments: "Assignments", coverage: "Coverage rules", holidays: "Holidays", leaves: "Leaves (selected month)" };
  return (
    <div className="space-y-3 p-4">
      <div className="flex flex-wrap gap-1">
        {Object.entries(names).map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`rounded-md px-3 py-1.5 text-sm ${tab === k ? "bg-indigo-600 text-white" : "bg-white border hover:bg-slate-50"}`}>{l}</button>))}
      </div>
      {tab === "assignments" && <BulkBrandAssign ref_={ref_} onDone={refresh} />}
      {tabs[tab]}
    </div>
  );
}