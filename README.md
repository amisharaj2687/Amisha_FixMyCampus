# FixMyCampus — Campus Maintenance Management Application

A centralized Flask + SQLite web application where students report campus maintenance issues, administrators prioritize and assign maintenance workers, staff log repairs with completion photos, and students verify or reopen complaints while preserving full audit history.

## Project Structure

- `app.py` — Flask app factory, configuration, and route registration
- `models.py` — SQLAlchemy models (`users`, `categories`, `buildings`, `complaints`, `activity_history`, `notifications`, `feedback`)
- `routes/` — Grouped route modules (`shared.py`, `student.py`, `admin.py`, `staff.py`)
- `templates/` — Bootstrap 5 + Jinja2 layouts and role-specific views
- `static/` — CSS assets (`css/styles.css`)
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
