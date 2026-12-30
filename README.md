# FixMyCampus — Campus Maintenance Management Application

A centralized Flask + SQLite web application where students report campus maintenance issues, administrators prioritize and assign maintenance workers, staff log repairs with completion photos, and students verify or reopen complaints while preserving full audit history.

![FixMyCampus Landing Page](static/images/screenshots/home-hero.png)

## Visual Architecture & Complaint Workflow

![FixMyCampus Campus Architecture](static/images/campus-architecture.svg)

![FixMyCampus 7-Step Complaint Workflow](static/images/lifecycle-visual.svg)

```mermaid
flowchart LR
    P["Pending (Student Submits)"] --> A["Assigned (Admin Dispatches)"]
    A --> I["In progress (Staff Starts)"]
    I --> R["Resolved (Staff Uploads Proof)"]
    R --> C["Closed (Student Confirms)"]
    R --> RO["Reopened (Same FMC-XXXX ID)"]
    RO --> A
```

## Website Screenshots

| Student Portal | Complaint Detail & Timeline |
|---|---|
| ![Student Dashboard](static/images/screenshots/student-dashboard.png) | ![Student Complaint Detail](static/images/screenshots/student-complaint-detail.png) |

| Admin Operations Queue | Admin Triage & Worker Matching |
|---|---|
| ![Admin Queue](static/images/screenshots/admin-queue.png) | ![Admin Triage](static/images/screenshots/admin-triage.png) |

| Maintenance Staff Worklist | Reports & CSV Analytics |
|---|---|
| ![Staff Worklist](static/images/screenshots/staff-worklist.png) | ![Admin Reports](static/images/screenshots/admin-reports.png) |

## Project Structure

- `app.py` — Flask app factory, configuration, and route registration
- `models.py` — SQLAlchemy models (`users`, `categories`, `buildings`, `complaints`, `activity_history`, `notifications`, `feedback`)
- `routes/` — Grouped route modules (`shared.py`, `student.py`, `admin.py`, `staff.py`)
- `templates/` — Bootstrap 5 + Jinja2 layouts and role-specific views
- `static/` — CSS assets (`css/styles.css`) and project visuals (`images/`)
- `tests/` — Workflow, validation, and role permission tests
- `seed.py` — Creates database tables and fictional demo accounts
- `requirements.txt` — Pinned dependency versions

## Setup & Startup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python seed.py
python app.py
```

Open `http://127.0.0.1:5050` in your browser.

### Fictional Demo Accounts
- **Admin:** `admin@fixmycampus.edu` / `Admin@123`
- **Staff (K. Das — Electrical):** `kdas@fixmycampus.edu` / `Staff@123`
- **Staff (A. Sen — Electrical):** `asen@fixmycampus.edu` / `Staff@123`
- **Staff (M. Ali — Plumbing):** `mali@fixmycampus.edu` / `Staff@123`
- **Student (Riya Sharma):** `riya@student.edu` / `Student@123`

## Running Tests

```bash
pytest -v
```
