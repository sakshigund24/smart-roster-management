// Visual language for the five statuses: solid colour + a distinct left bar so they stay distinguishable
// for colour-blind users and in print.
export const STATUS = {
  WORK:  { code: "W",  label: "Working",        cls: "bg-emerald-200 text-emerald-900 border-l-2 border-emerald-600" },
  OFF:   { code: "WO", label: "Weekly off",     cls: "bg-slate-200 text-slate-600 border-l-2 border-slate-400" },
  HOL:   { code: "PH", label: "Public holiday", cls: "bg-amber-200 text-amber-900 border-l-2 border-amber-500" },
  LEAVE: { code: "L",  label: "Leave",          cls: "bg-sky-200 text-sky-900 border-l-2 border-sky-600" },
  COMP:  { code: "CO", label: "Comp-off",       cls: "bg-violet-200 text-violet-900 border-l-2 border-violet-600" },
};
export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const MONTHS = ["January","February","March","April","May","June","July","August","September","October","November","December"];

export function nextMonth(today = new Date()) {
  const m = today.getMonth() + 2;               // JS month is 0-based, +1 for "next"
  return m > 12 ? { year: today.getFullYear() + 1, month: 1 } : { year: today.getFullYear(), month: m };
}
export const fmtDate = (iso) => {
  const d = new Date(iso + "T00:00:00");
  return `${WEEKDAYS[(d.getDay() + 6) % 7]} ${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)}`;
};
export const pad = (n) => String(n).padStart(2, "0");
export const sevCls = {
  error: "bg-red-100 text-red-700 border-red-200",
  warning: "bg-amber-100 text-amber-800 border-amber-200",
  info: "bg-sky-100 text-sky-700 border-sky-200",
};
// roster status derived by the backend from the real validation result
export const STATUS_CHIP = {
  OPTIMAL: "bg-emerald-600 text-white",
  FEASIBLE: "bg-amber-500 text-white",
  INFEASIBLE: "bg-red-600 text-white",
};
export const STATUS_HELP = {
  OPTIMAL: "All mandatory constraints are satisfied and nothing needs attention.",
  FEASIBLE: "All mandatory constraints are satisfied, but some preferences / risks are flagged.",
  INFEASIBLE: "Mandatory constraints cannot be satisfied – see the conflicts list.",
};
export const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};