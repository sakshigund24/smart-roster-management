# Smart Roster Management System

A browser-based tool that lets an operations manager **generate, validate, edit and publish monthly rosters** for a multi-brand, multi-process, multi-pod support operation — and see exactly what breaks (and how to fix it) when availability changes.

**Stack:** React 18 + Tailwind CSS (Vite) · Python FastAPI · PostgreSQL (SQLAlchemy 2) · **Google OR-Tools CP-SAT** constraint solver.

> The goal is to solve the *scheduling problem*, not to digitise a spreadsheet. Roster generation is done by an optimisation model; correctness is judged by a **separate, independent validator**; every conflict is flagged, explained and comes with candidate resolutions.

---

## Contents
1. [Quick start](#1-quick-start) · 2. [Deploy a public URL](#2-deploy-a-public-url) · 3. [Demo walkthrough](#3-demo-walkthrough-for-the-3-5-minute-video) · 4. [Architecture](#4-architecture) · 5. [Rules & assumptions](#5-rules--assumptions) · 6. [Sample data](#6-sample-data) · 7. [Feature map vs. the brief](#7-feature-map-vs-the-brief) · 8. [Tell us how you think](#8-tell-us-how-you-think) · 9. [Tests](#9-tests) · 10. [API](#10-api) · 11. [Submission checklist](#11-submission-checklist)

---

## 1. Quick start

### Option A — Docker (recommended, one command)
Requires Docker + Docker Compose.
```bash
docker compose up --build
```
Open **http://localhost:8080** (UI) · API docs at **http://localhost:8000/docs**.
PostgreSQL starts automatically; the sample dataset is loaded on first start (`AUTO_SEED=true`).

### Option B — Run locally without Docker
Prerequisites: **Python 3.11+**, **Node 18+**, **PostgreSQL 14+**.

**1. Database**
```bash
# create a database and user (psql as a superuser)
psql -c "CREATE USER roster WITH PASSWORD 'roster';"
psql -c "CREATE DATABASE roster OWNER roster;"
```

**2. Backend**
```bash
cd backend
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                      # edit DATABASE_URL if needed
uvicorn app.main:app --reload --port 8000
```
Tables are created and the sample data is seeded automatically on first start.

**3. Frontend** (new terminal)
```bash
cd frontend
npm install
npm run dev                                               # http://localhost:5173  (proxies /api → :8000)
```

### Environment variables (`.env.example`)
| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://roster:roster@localhost:5432/roster` | `postgres://` / `postgresql://` URLs from hosts are auto-converted |
| `AUTO_SEED` | `true` | load sample data if the DB is empty |
| `SOLVER_TIME_LIMIT_SECONDS` | `15` | cap for one CP-SAT run (the sample solves in < 1 s) |
| `CORS_ORIGINS` | `*` | only needed if UI and API are on different domains |
| `STATIC_DIR` | – | if set, FastAPI also serves the built React app (single-container deploy) |
| `VITE_API_URL` (frontend) | empty | API origin if hosted separately from the UI |

Reset to the sample data at any time: `POST /api/admin/reseed` (or open `/docs` and run it).

---

## 2. Deploy a public URL

The root `Dockerfile` builds the React app and serves it from FastAPI, so **one web service + one PostgreSQL** is enough.

**Render (free tier):** push the repo to GitHub → *New → Blueprint* → select the repo. `render.yaml` provisions the web service and the database, wires `DATABASE_URL`, and the sample data loads on first boot. (Free instances sleep; the first request after idle takes ~30 s.)

**Railway / Fly / any Docker host:** deploy the root `Dockerfile`, add a PostgreSQL plugin and set `DATABASE_URL`. Port is taken from `$PORT`.

**Split hosting (Vercel/Netlify UI + Render API):** deploy `backend/` as a Docker service, set `CORS_ORIGINS=https://your-ui-domain`, and build the frontend with `VITE_API_URL=https://your-api-domain`.

---

## 3. Demo walkthrough (for the 3–5 minute video)

The sample month is **the month after the day you first start the app** (e.g. January 2027). Everything below is already in the seed data.

1. **Generate** — *Roster* tab → *Generate roster*. CP-SAT builds a month for 36 people in well under a second. Header shows solver status, coverage %, errors/warnings.
2. **Different views** — switch *Company → Pod → Brand → Process → Employee*. In Brand/Process views the red/green rows show `covered/required` for every day, so you can see at a glance whether a brand's operating requirement is met. Sundays/holidays are shaded; 365-day brands (e.g. *Glowkart*) show coverage on Sundays and public holidays, Sunday-off brands show `·` (not operating).
3. **Conflict detection** — pick brand **GreenLeaf Tea**: a single-resource brand whose only employee (Rahul) has approved leave → 2 red *No coverage* gaps with the cause spelled out. The roster is **not** silently "fixed" or wrongly generated; click **Find resolutions** to see same-pod cross-cover options (adds a BACKUP assignment) and why other people cannot help.
4. **Manual edit + validation** — click any cell, choose a status: the dialog shows the **validated impact before applying** ("errors 2 → 3, new gap in …"). Applied edits are *locked* (blue dot) and survive regeneration.
5. **Publish gate** — try *Publish…*: blocked while errors remain; you may override with a note that goes into the audit log.
6. **Handle a change** (the key scenario) — *Handle a change* tab → **Aarav Mehta** (sole employee of 365-day brand *Glowkart*, backup floater Manish) unavailable **9–10 Jan** → *Analyse impact*. The app flags the new gap on Sunday 10 Jan, proposes *"Manish works Sunday and moves his off to Friday"* (fully resolves, no side effects) and shows an automatic **minimal-change re-plan** (2 cells change, nobody else is touched). Choose *Record absence & auto re-plan*.
7. **Setup** — add a brand / process / employee / assignment / coverage rule / holiday in *Setup*; the roster is marked *stale* and *Re-solve with minimal changes* absorbs the change. No code changes needed.
8. **Extras** — *Compare plans* (balanced vs preference-first vs fairness-first), *CSV export*, *Activity* feed (audit log + "published roster changed" notifications).

---

## 4. Architecture

```
React + Tailwind (Vite)  ──HTTP/JSON──►  FastAPI  ──SQLAlchemy──►  PostgreSQL
 Roster · Handle a change · Setup          │
                                           ▼
                                  engine/ (pure Python, no DB)
              context ──► solver (CP-SAT)      generates a roster
                      ├─► allocation           who covers which process on a day
                      ├─► validator            independent hard/soft rule checker
                      ├─► suggest              resolution options for a gap
                      └─► impact               what-if for an availability change
```
* `backend/app/models.py` – relational model. `seed.py` – sample data. `services/roster_service.py` – DB ⇄ engine glue.
* The **engine never touches the database**: it works on an in-memory snapshot (`Ctx`), which makes it unit-testable and fast to run what-ifs on.
* The UI is a thin client: all rules live in the backend, so UI and API can never disagree about validity.

### Data model
```
Pod ─< Employee ─< Assignment >─ Process >─ Brand           Holiday
        │            (PRIMARY | BACKUP,       └─< CoverageOverride (weekday / date → min staff)
        │             allocation %)
        └─< Leave (LEAVE | COMP_OFF | SICK; APPROVED | PENDING | REJECTED)
Roster ─< RosterEntry (employee × date → WORK | OFF | HOL | LEAVE | COMP, locked?)      ActivityLog
```

---

## 5. Rules & assumptions

**Operating calendar ≠ employee schedule.** A *process* has an operating calendar (what the client needs); an *employee* has availability, rest rules and leave. The roster is the intersection, solved over time.

| Process calendar | Meaning |
|---|---|
| `365` | every day incl. Sundays and public holidays |
| `DAILY_EXCEPT_HOLIDAYS` | every day (incl. Sundays) except public holidays |
| `SUN_HOLIDAYS_OFF` | Mon–Sat, Sundays and public holidays off |
| `CUSTOM` | chosen weekdays, optional "operates on holidays" |

Minimum staffing: `min_coverage` per process + *Coverage rules* by weekday or specific date (date > weekday > default).

**Mandatory (hard) constraints**
* Approved leave / comp-off → not working · manager-locked cells are respected
* Weekly rest: each Mon–Sun block has at most `7 − weekly_offs` working days (pro-rated for partial weeks at month edges)
* Max consecutive working days (default 6)
* Fixed weekly-off weekday of an employee
* An employee is only rostered on days when at least one of their processes operates (employees with no assignments, e.g. pod leads, follow Mon–Sat excl. holidays)
* Capacity: one working person can serve at most `max_concurrent_brands` brands per day

**Client coverage** is *modelled as the highest-priority objective* (penalty 10 000 per missing person-slot) instead of a hard constraint — see Q5 for why.

**Preferences (soft):** preferred off weekdays, pending leave requests, fair spread of Sunday/holiday work, stability vs the previous roster. They can never override client coverage.

**Other assumptions** (all configurable): 1 weekly off per employee; public holidays count as rest days; a working employee covers *all* their assigned processes in a brand simultaneously (that is what "one person handles every process of the brand" means); a BACKUP resource is used only when needed (small penalty prefers primaries); public holidays in the seed are an illustrative Indian list; roster rules are applied inside the selected month only (no carry-over of consecutive days from the previous month); leave dates are whole days; shifts are modelled as a window check (`SHIFT_MISMATCH` warning), not as intra-day scheduling.

---

## 6. Sample data
36 employees · 20 brands · 39 processes · 4 pods (each with a lead).
* **16 of 20 brands (80%) have one dedicated employee** handling all their processes (1–3 processes each).
* **4 brands have 2–3 employees**, with split processes (CS / ACC / NDR) *and* overlapping ones (e.g. Lumina: two people share CS and two share NDR; Verdant: three share CS with 2 required on Sundays).
* Mixed calendars across brands *and* inside one brand (e.g. CS 365 days while ACC is Mon–Sat).
* **5 floater employees** are BACKUP resources for single-resource brands that run 7 days a week — a lone employee physically cannot cover 365 days with weekly offs, so the model makes that explicit (and flags brands that lack a backup via the `NO_BACKUP` warning).
* Fixed weekly offs, preferred off days, planned leaves, a comp-off, a pending request, and one deliberate unresolvable gap (GreenLeaf Tea) so conflict detection is visible immediately.

---

## 7. Feature map vs. the brief

| Brief | Where |
|---|---|
| ≥30 employees, brands, processes, pods, leads, multi-assignment | seed + *Setup* (full CRUD, no code changes) |
| Working-day rules, min coverage, weekday/date overrides | process calendars + *Coverage rules* |
| Availability, weekly offs, leaves, comp-offs, holidays | employee rules, *Leaves*, *Holidays* |
| Generate monthly roster | CP-SAT solver (`engine/solver.py`) |
| Company / pod / brand / process / employee views | *Roster* tab |
| Conflict & coverage-gap detection before publishing | `engine/validator.py`, publish gate |
| Mandatory vs preference | `error` vs `warning` severities; solver priorities |
| Manual edits with validation | cell editor with dry-run impact, locks |
| Handling changes | *Handle a change*: impact, resolutions, minimal-change re-plan |
| Optional: fairness, preferences, auto-regeneration, backup recommendations, plan comparison, publish workflow, notifications, CSV export, dynamic brands/pods/processes | all implemented (see UI) |

---

## 8. Tell Us How You Think

### 1. How did you model employees, brands, processes, pods, and their relationships?

A brand has processes, such as Customer Support or Abandoned Cart. Each process has its own working days and the minimum number of people it needs. Employees belong to a pod, and each pod has a lead. An assignment links an employee to a process as either primary or backup, and one employee can have many assignments. I kept the client's working calendar separate from the employee's own schedule. The roster is where the two meet.

### 2. How does your system generate a roster and check that the rules are met?

A Google OR-Tools solver decides who works each day. It must follow the hard rules: approved leave, weekly offs, a limit on consecutive working days, and locked cells. It also tries to cover every client slot and follows employee preferences wherever possible. A separate validator then checks the finished roster from scratch and lists every problem. Manual edits go through the same validator.

### 3. How did you handle single-resource brands and brands with several employees?

Both use the same model. A single-resource brand has one primary employee assigned to all its processes. If that brand operates 365 days, the tool identifies that one person cannot cover every day. The sample data adds backup floaters for those brands. A multi-employee brand can split processes between people or share them, and the solver distributes weekly offs so that someone is always available.

### 4. What happens when the one person who handles a whole brand is unavailable on a required day?

The tool raises a red `NO_COVERAGE` error that identifies the brand, the day, and the reason. Find Resolutions then looks for available backups and same-pod employees, or suggests swapping someone's weekly off. Each option is tested first, and any option that could create another problem is shown as blocked with the reason. Unavailable employees are never suggested. If no safe option exists, the gap stays flagged for the manager.

### 5. How does your system handle conflicting requirements or insufficient staffing?

There is a clear priority order:

1. Must-follow rules, such as approved leave and weekly rest.
2. Client coverage.
3. Employee preferences and fairness.

Coverage is not a hard constraint because an impossible month would otherwise simply return no solution. Instead, the solver builds the best roster it can and lists exactly which slots remain uncovered. The manager can then review the gaps and decide what to do.

### 6. What did you automate, and what stays under human control? Why?

**Automated:**
- Generating the roster.
- Validating every edit.
- Finding and testing backup options.
- Recalculating affected schedules.
- Comparing plans.
- Recording an activity history.

**Manager-controlled:**
- Approving leave.
- Choosing a backup.
- Locking cells.
- Publishing the roster.
- Overriding the publish block.

Rosters affect employees and client commitments, and the manager knows things the system cannot. So the tool recommends and explains, while the human makes the final decision.

### 7. If the company doubled its team and brands, what would you change?

The solver already handles the current team size in seconds. To support further growth, I would:
- Split the solving process by pod and run those parts in parallel.
- Run roster generation as a background job with a progress indicator.
- Validate only the days that change.
- Add database indexes and pagination.
- Introduce user logins and different roles so pod leads can approve rosters before managers publish them.

### 8. With one more week, what would you improve first?

1. **Previous-month carry-over:** Carry the previous month's working streaks into the next month so the consecutive-working-days rule is accurate at the start of each month.
2. **Approval workflow:** Add a proper approval process (pod lead approval followed by manager publishing) with email or Slack notifications.
3. **Automatic comp-offs:** Award compensatory offs when someone works on a Sunday or holiday.
4. **Multi-person swaps:** Suggest swaps involving two or three employees and add plain-English explanations of conflicts.
5. **Authentication and permissions:** Introduce user logins and access permissions for each pod.

---

## 9. Tests
```bash
cd backend
pip install -r requirements.txt
pytest -q          # 17 tests: engine guarantees + API flows (runs on SQLite; the code is DB-agnostic)
```
What is covered: sample-data shape (≥30 employees, 80 % single-resource brands), solver never violates hard rules, calendars respected, 365-day coverage incl. Sundays, peak-day overrides, locks survive regeneration, validator catches manual breakage, unresolvable gap flagged with cross-cover suggestion, CRUD, edit dry-run, publish gate, impact/apply-change, export and plan comparison. The application itself was also exercised end-to-end against PostgreSQL 16.

## 10. API
Interactive docs: `/docs`. Main endpoints: `POST /api/rosters/generate` · `GET /api/rosters/by-month/{y}/{m}` · `POST /api/rosters/{id}/edit` (`dry_run`) · `GET /api/rosters/{id}/suggestions` · `POST /api/rosters/{id}/impact` · `POST /api/rosters/{id}/apply-change` · `POST /api/rosters/{id}/publish` · `POST /api/rosters/compare` · `GET /api/rosters/{id}/export.csv` · CRUD under `/api/{employees,pods,brands,processes,assignments,coverage-overrides,holidays,leaves}` · `GET /api/activity`.

## 12. Update — regenerate, minimal change, compare, change workflow

**Run (unchanged):** backend `cd backend && pip install -r requirements.txt && uvicorn app.main:app --port 8000`; frontend `cd frontend && npm install && npm run dev` (or `npm run build`, served by the backend). Existing databases are migrated automatically on start (`ensure_schema()` adds `rosters.version` and the `roster_versions` table; no data is lost). Tests: `cd backend && pytest -q`.

**Algorithm.** CP-SAT variables `w[e,d]` (works) and `b[e,d,brand]` (serves a brand, with overlap exclusion). *Hard:* approved leave/comp-off, manager locks, holidays/calendars, weekly rest, max consecutive days. *Coverage* is a heavily penalised shortfall (so an impossible month still yields a roster plus an explicit gap list). *Soft:* preferences, pending leave, Sunday/holiday fairness, weekly-off spread, stability vs the previous roster. An independent validator re-derives every issue from the cells; status = OPTIMAL (no errors/warnings), FEASIBLE (mandatory met, preferences violated), INFEASIBLE (mandatory not met). Minimal-change and change-handling use `repair()`: re-solve only the affected people/weeks, freeze everyone else (weekly offs and locks included), widening the scope only if needed.

**New/changed endpoints** (see `/docs`): `POST /api/rosters/generate` (`vary`, `keep_locks`, returns `diff`), `POST /api/rosters/{id}/minimal-change`, `POST /api/rosters/compare` + `POST /api/rosters/adopt`, `POST /api/rosters/{id}/impact`, `POST /api/rosters/{id}/apply-change`, `POST /api/rosters/{id}/edits` (lock/unlock), `GET /api/rosters/{id}/versions`, `GET /api/rosters/{id}/export.csv?layout=wide|long`, publish with `override`, `POST /api/assignments/bulk-brand`. Actor is taken from the `X-Actor` header.

## 11. Submission checklist
Send to **ozair.shaikh@datastraw.in, aryan.jaiswal@datastraw.in** (CC **talent@datastraw**), subject `Smart Roster Management System Assignment - [Your Full Name]`, including: application URL · GitHub repository · working LinkedIn URL · approach note.

> **Approach note (2–3 sentences, edit freely):** I modelled demand (process operating calendars + coverage rules) separately from supply (employees, leave, rest rules, backup assignments) and generate the roster with an OR-Tools CP-SAT model in which client coverage outranks preferences but never overrides weekly-off or leave entitlements. An independent validator re-checks every roster and manual edit, flags each gap with its cause, and a suggestion/impact engine proposes swaps, backups and minimal-change re-plans when availability changes. The result is a FastAPI + PostgreSQL + React/Tailwind app with 36 sample employees across 20 brands that never silently produces an invalid roster.
