import { useCallback, useEffect, useState } from "react";
import { api, getActor, setActor } from "./api.js";
import RosterPage from "./pages/RosterPage.jsx";
import WhatIfPage from "./pages/WhatIfPage.jsx";
import SetupPage from "./pages/SetupPage.jsx";
import ActivityPage from "./pages/ActivityPage.jsx";
import { ToastProvider } from "./components/Toast.jsx";
import { nextMonth } from "./util.js";

const TABS = [["roster", "Roster"], ["whatif", "Handle a change"], ["setup", "Setup"], ["activity", "Activity"]];

export default function App() {
  const [tab, setTab] = useState("roster");
  const [ref_, setRef] = useState(null);
  const [month, setMonth] = useState(nextMonth());
  const [err, setErr] = useState("");
  const [actor, setActorState] = useState(getActor());

  const reload = useCallback(async () => {
    try { setRef(await api.get("/api/reference")); setErr(""); } catch (e) { setErr(e.message); }
  }, []);
  useEffect(() => { reload(); }, [reload]);

  return (
    <ToastProvider>
      <div className="min-h-screen">
        <header className="sticky top-0 z-40 border-b bg-white">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2">
            <div className="text-lg font-bold text-indigo-700">▦ Smart Roster</div>
            <nav className="flex flex-wrap gap-1">
              {TABS.map(([k, l]) => (
                <button key={k} onClick={() => setTab(k)}
                  className={`rounded-md px-3 py-1.5 text-sm font-medium ${tab === k ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:bg-slate-100"}`}>{l}</button>))}
            </nav>
            <div className="ml-auto flex items-center gap-3 text-xs text-slate-500">
              <label className="flex items-center gap-1" title="Recorded in the Activity log for every change you make">
                Acting as
                <input className="input !w-40 !py-1" value={actor} maxLength={60}
                  onChange={(e) => { setActorState(e.target.value); setActor(e.target.value); }} />
              </label>
              <a className="hover:underline" href={`${api.base}/docs`} target="_blank" rel="noreferrer">API docs ↗</a>
            </div>
          </div>
        </header>
        {err && <div className="m-4 rounded border border-red-300 bg-red-50 p-3 text-sm text-red-700">Cannot reach the API: {err}</div>}
        {ref_ && (
          <main>
            {tab === "roster" && <RosterPage ref_={ref_} month={month} setMonth={setMonth} />}
            {tab === "whatif" && <WhatIfPage ref_={ref_} month={month} />}
            {tab === "setup" && <SetupPage ref_={ref_} reload={reload} month={month} />}
            {tab === "activity" && <ActivityPage />}
          </main>
        )}
        {!ref_ && !err && <div className="p-8 text-sm text-slate-500">Loading…</div>}
      </div>
    </ToastProvider>
  );
}