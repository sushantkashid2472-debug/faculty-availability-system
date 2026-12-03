# Faculty Availability & Lecture Management System — Project Stack, Tools & Architecture

**Institution / Department:** ASM's IBMR — MCA Department  
**Project Directory:** `/Users/sushant/.gemini/antigravity/scratch/faculty-availability-app`  
**Version:** 2.0 (Updated with Forgot/Reset Password, Timetable Management & Modern UI)

---

## 1. Executive Overview

The **Faculty Portal** is a full-stack Python web application built to streamline academic coordination between **HOD / Admin**, **Faculty**, and **Students**. It provides real-time faculty availability tracking, clash-free weekly timetable management, lecture reschedule approvals, leave workflows, department announcements, an interactive events & guest lecture calendar with RSVPs, and secure password recovery.

---

## 2. Technology Stack & Tools Used

| Layer | Technology / Tool | Version / Module | Purpose in Project |
| :--- | :--- | :--- | :--- |
| **Language & Runtime** | Python | `3.9.6` (compatible 3.9–3.14) | Core backend application logic and database scripting |
| **Environment & Packaging** | `venv`, `pip`, `requirements.txt` | Python stdlib `venv` | Isolated dependency management inside `.venv/` |
| **Web Framework** | **Flask** | `Flask 3.1.3` (`>=3.0.0`) | HTTP routing, request/response handling, session cookies, flash alerts, context processors |
| **Templating Engine** | **Jinja2** | Bundled with Flask (`3.1.6`) | Server-side HTML rendering, template inheritance (`base.html`), partials |
| **Database** | **SQLite 3** | Python stdlib `sqlite3` (`database.db`) | Lightweight relational database with foreign-key enforcement (`PRAGMA foreign_keys = ON`) |
| **Password Security** | **Werkzeug Security** | `Werkzeug 3.1.9` (`>=3.0.0`) | Salted password hashing (`generate_password_hash`) and verification (`check_password_hash`) |
| **Cryptographic Compat** | **cryptography** | `cryptography 51.0.0` (`>=41.0.0`) | `Scrypt` KDF polyfill for macOS Python 3.9 (LibreSSL) compatibility |
| **Token & Auth Primitives** | `secrets`, `hashlib`, `re`, `functools.wraps` | Python stdlib | Secure reset tokens, 6-digit OTPs, SHA-256 token hashing, regex validation, RBAC decorators |
| **Frontend Styling** | **Modular CSS3** | Custom CSS (`static/css/*.css`) | Responsive Grid/Flexbox layouts, Light/Dark CSS variables, glassmorphic auth UI, modals |
| **Typography & Icons** | **Plus Jakarta Sans** + **Inline SVGs** | Google Fonts + SVG | Clean modern typography and zero-dependency vector UI icons |
| **Client Interactivity** | **Vanilla JavaScript (ES6+)** | `static/js/main.js` | Live form validation, password toggles, demo chips, table search, filters, modals, calendar, theme toggle |

---

## 3. Why Each Tool Was Chosen

### Python + Flask (instead of Django or FastAPI + React)
- **Simplicity & Maintainability:** Flask is minimal and explicit—every route, SQL query, and role check in `app.py` is easy to inspect, debug, and extend for an academic project without heavy framework boilerplate.
- **Built-in Web Primitives:** Flask bundles **Jinja2**, signed **session cookies**, and **flash messages**, eliminating the need to wire separate frontend/backend servers or CORS configurations.

### SQLite 3 (`sqlite3`) (instead of PostgreSQL / MySQL)
- **Zero-Configuration Portability:** The entire database lives in a single file (`database.db`), requiring no external database daemon or credentials to run locally or submit/archive.
- **Relational Integrity:** Using `PRAGMA foreign_keys = ON` enforces cascading deletes and strict `CHECK` constraints across users, faculty, timetables, leaves, events, and password resets.
- **Safe Incremental Evolution:** `init_db()` and `_ensure_column()` in `database.py` apply non-destructive schema migrations automatically at startup without wiping existing records.

### Werkzeug + `cryptography` + `secrets` / `hashlib`
- **Strong Password Hashing:** Passwords are never stored in plaintext; `Werkzeug` handles salted `scrypt` hashing and timing-safe verification.
- **Cross-Platform macOS Compatibility:** macOS system Python 3.9 builds against LibreSSL, which omits `hashlib.scrypt`. Adding `cryptography`'s OpenSSL-backed `Scrypt` polyfill ensures existing `scrypt` database hashes and password resets work identically on both macOS and newer Python environments (e.g., Python 3.14).
- **Secure Password Recovery:** `secrets.token_urlsafe(32)` and `secrets.randbelow(1000000)` generate unpredictable reset links and 6-digit OTPs, while `hashlib.sha256` ensures only token hashes are persisted in `password_resets` with a 15-minute expiration.

### Jinja2 + Modular CSS3 + Vanilla JavaScript (instead of React/Next.js or Bootstrap/Tailwind)
- **Zero Build Pipeline:** No Node.js, Webpack, or Vite bundler is needed—editing a template, CSS module, or `main.js` takes effect immediately with Flask's debug reloader.
- **Design System Control:** Splitting styles into `variables.css`, `layout.css`, `auth.css`, `components.css`, and `events.css` keeps tokens centralized and enables instant **Light / Dark Mode** switching via `[data-theme="dark"]` and `localStorage`.
- **Fast Progressive Enhancement:** `main.js` enhances server-rendered HTML with real-time table filtering, status/day filter pills, Edit/Reschedule modals, and an interactive Events calendar while keeping core form submissions reliable on the server.

---

## 4. Database Schema Architecture (`database.py`)

The database contains **9 relational tables**:

1. **`users`** — Core authentication accounts (`id`, `name`, `email`, `password`, `role` in `student | faculty | admin`).
2. **`faculty`** — Faculty profile and live presence (`user_id`, `department`, `status` in `Available | Busy | On Leave`).
3. **`timetable`** — Weekly lecture slots (`faculty_id`, `subject`, `class_name`, `room`, `day`, `start_time`, `end_time`).
4. **`leaves`** — Student & faculty leave applications (`user_id`, `day`, `leave_date`, `from_time`, `to_time`, `reason`, `status`, `hod_remark`).
5. **`reschedule_requests`** — Faculty requests to move a lecture slot (`timetable_id`, `new_date`, `new_time`, `new_day`, `new_start_time`, `new_end_time`, `new_room`, `reason`, `status`, `hod_remark`).
6. **`announcements`** — Department notices (`title`, `message`, `date`, `author_name`).
7. **`events`** — Seminars, guest lectures, hackathons, workshops, placement drives (`title`, `category`, `event_date`, `start_time`, `end_time`, `venue`, `speaker`, `description`, `created_by`).
8. **`event_rsvps`** — Unique `(event_id, user_id)` registrations for events.
9. **`password_resets`** — Time-limited single-use password reset tokens (`user_id`, `token_hash`, `otp_code`, `expires_at`, `used`).

---

## 5. System Architecture & Request Flow

The application follows a **Server-Rendered 3-Layer Architecture** (Presentation → Application/Controller → Data Persistence):

```mermaid
flowchart TD
    U[Browser UI: Jinja2 + Modular CSS + Vanilla JS] -->|HTTP GET / POST| F[Flask App Router: app.py]
    F --> G{Auth & RBAC Decorators}
    G -->|Unauthenticated| L[/login, /forgot-password, /reset-password/]
    G -->|role = admin| A[/admin, /timetable CRUD, /admin/* approvals/]
    G -->|role = faculty| FAC[/faculty, /timetable reschedule, /events/add/]
    G -->|role = student| STU[/student, /student/leave, /events RSVP/]
    A & FAC & STU & L --> V[Validation, Clash Detection & Crypto Layer]
    V -->|SQLite Queries + PRAGMA foreign_keys| DB[(database.db)]
    DB -->|Rows| F
    F -->|Render Template + Context + Flash| U
```

### Key Operational Flows

1. **Authentication & Lockout Flow (`/login`)**
   - Client-side validation in `main.js` checks email format and password length (`6–128` chars).
   - Server verifies credentials via `check_password_hash`; `5` consecutive wrong attempts trigger a `5`-minute account lockout (`failed_logins`).
   - Successful login stores `user_id`, `name`, and `role` in Flask's signed session cookie and redirects to `/admin`, `/faculty`, or `/student`.

2. **Forgot & Reset Password Flow (`/forgot-password` → `/reset-password`)**
   - User submits their registered email on `/forgot-password`.
   - Server invalidates prior unused tokens, creates a 15-minute `password_resets` record storing `SHA-256(token)` and a 6-digit `otp_code`, and renders an **Instant Campus Mail Preview** card with both the reset link and OTP.
   - Submitting `/reset-password` (via token link or email + OTP) validates expiry and password match, updates `users.password`, marks the token `used = 1`, and clears any active login lockout.

3. **Timetable Management & Clash-Free Rescheduling (`/timetable`)**
   - **Admin/HOD** creates, edits (via modal), or deletes lecture slots. Before saving, `_find_timetable_clash()` verifies there is no time overlap (`start < existing_end AND end > existing_start`) for either the **same faculty member** or the **same room** on that day.
   - **Faculty** submits a reschedule proposal on any of their own slots. `_find_timetable_clash()` validates the proposed time/room upfront and stores a `Pending` row in `reschedule_requests`.
   - **Admin/HOD** approves or rejects the request; upon approval, the server re-checks for clashes and automatically updates the `timetable` table.

4. **Leave & Availability Sync Flow**
   - Students and faculty apply for leave via `_leave_section.html` (overlapping non-rejected leaves are blocked).
   - When HOD approves a **faculty leave** dated for `today`, `app.py` automatically updates that faculty member's status to `On Leave` so students immediately see the updated presence.

---

## 6. Project Directory Structure

```text
faculty-availability-app/
├── app.py                     # Flask application, routes, RBAC, validation & clash logic
├── database.py                # SQLite schema, migrations (_ensure_column) & seed data
├── database.db                # Persistent SQLite database file
├── requirements.txt           # Python dependencies (Flask, Werkzeug, cryptography)
├── PROJECT_DOCUMENTATION.md   # Architecture, stack & rationale (Markdown)
├── PROJECT_DOCUMENTATION.docx # Architecture, stack & rationale (Word document)
├── static/
│   ├── style.css              # CSS entry point importing modular stylesheets
│   ├── css/
│   │   ├── variables.css      # Light/Dark theme tokens & base typography
│   │   ├── layout.css         # Sidebar shell, page header, responsive layout
│   │   ├── auth.css           # Split-screen login, forgot/reset password & demo chips
│   │   ├── components.css     # Stat cards, weekly grid, modals, tables, badges, alerts
│   │   └── events.css         # Events calendar & category pill styling
│   └── js/
│       └── main.js            # Theme toggle, validation, filters, modals & calendar JS
└── templates/
    ├── base.html              # Master shell, navigation sidebar & theme initializer
    ├── login.html             # Sign-in page with Forgot Password & Quick Demo Access
    ├── forgot_password.html   # Email recovery & Instant Campus Mail Preview
    ├── reset_password.html    # Token / 6-digit OTP password reset form
    ├── admin.html             # HOD Command Center (approvals, directory, notices)
    ├── faculty.html           # Faculty workspace (live status, timetable, notices, leaves)
    ├── student.html           # Student hub (faculty presence filters, timetable, notices)
    ├── timetable.html         # Weekly timetable matrix, CRUD modals & reschedules
    ├── events.html            # Department event & guest lecture calendar
    ├── profile.html           # Account identity & change-password settings
    ├── _leave_section.html    # Shared leave request form & history partial
    └── _upcoming_events.html  # Shared dashboard upcoming events widget
```
