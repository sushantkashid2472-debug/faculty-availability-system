import hashlib
import os
import sqlite3
from werkzeug.security import generate_password_hash

if not hasattr(hashlib, "scrypt"):
    try:
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt as _CryptoScrypt

        def _scrypt_compat(password, *, salt, n, r, p, maxmem=0, dklen=64):
            kdf = _CryptoScrypt(salt=salt, length=dklen, n=n, r=r, p=p)
            return kdf.derive(password)

        hashlib.scrypt = _scrypt_compat
    except ImportError:
        pass

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    email     TEXT NOT NULL UNIQUE,
    password  TEXT NOT NULL,
    role      TEXT NOT NULL CHECK (role IN ('student','faculty','admin'))
);

CREATE TABLE IF NOT EXISTS faculty (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL UNIQUE,
    department  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'Available'
                CHECK (status IN ('Available','Busy','On Leave')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS timetable (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    faculty_id  INTEGER NOT NULL,
    subject     TEXT NOT NULL,
    class_name  TEXT NOT NULL,
    room        TEXT NOT NULL,
    day         TEXT NOT NULL,
    start_time  TEXT NOT NULL,
    end_time    TEXT NOT NULL,
    FOREIGN KEY (faculty_id) REFERENCES faculty(id) ON DELETE CASCADE
);

-- Leave requests: students AND faculty both apply here, HOD approves/rejects
CREATE TABLE IF NOT EXISTS leaves (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    day         TEXT NOT NULL,
    leave_date  TEXT NOT NULL,
    from_time   TEXT NOT NULL,
    to_time     TEXT NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'Pending'
                CHECK (status IN ('Pending','Approved','Rejected')),
    hod_remark  TEXT,
    applied_on  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reschedule_requests (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    timetable_id   INTEGER NOT NULL,
    new_date       TEXT,
    new_time       TEXT,
    new_day        TEXT,
    new_start_time TEXT,
    new_end_time   TEXT,
    new_room       TEXT,
    reason         TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'Pending'
                   CHECK (status IN ('Pending','Approved','Rejected')),
    hod_remark     TEXT,
    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (timetable_id) REFERENCES timetable(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS announcements (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    message     TEXT NOT NULL,
    date        TEXT NOT NULL DEFAULT CURRENT_DATE,
    author_name TEXT NOT NULL DEFAULT 'HOD Admin'
);

CREATE TABLE IF NOT EXISTS password_resets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    token_hash  TEXT NOT NULL UNIQUE,
    otp_code    TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    used        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT 'Seminar'
                CHECK (category IN ('Seminar','Guest Lecture','Hackathon','Placement Drive','Workshop','Other')),
    event_date  TEXT NOT NULL,
    start_time  TEXT NOT NULL,
    end_time    TEXT NOT NULL,
    venue       TEXT NOT NULL,
    speaker     TEXT,
    description TEXT,
    created_by  INTEGER,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS event_rsvps (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(event_id, user_id),
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
"""


def _ensure_column(db, table, column, definition):
    """Safely add a column to an existing SQLite table if missing."""
    cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    """Create tables (safe to run many times) and add sample data once."""
    from datetime import date, timedelta
    db = sqlite3.connect(DB)
    db.execute("PRAGMA foreign_keys = ON")
    events_existed = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
    ).fetchone() is not None
    db.executescript(SCHEMA)

    # Non-destructive migrations for existing databases
    _ensure_column(db, "reschedule_requests", "new_day", "TEXT")
    _ensure_column(db, "reschedule_requests", "new_start_time", "TEXT")
    _ensure_column(db, "reschedule_requests", "new_end_time", "TEXT")
    _ensure_column(db, "reschedule_requests", "new_room", "TEXT")
    _ensure_column(db, "reschedule_requests", "hod_remark", "TEXT")
    _ensure_column(db, "reschedule_requests", "created_at", "TEXT")
    _ensure_column(db, "announcements", "author_name", "TEXT NOT NULL DEFAULT 'HOD Admin'")

    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        def add_user(name, email, pw, role):
            return db.execute(
                "INSERT INTO users (name,email,password,role) VALUES (?,?,?,?)",
                (name, email, generate_password_hash(pw), role)).lastrowid

        add_user("HOD Admin", "admin@college.com", "admin123", "admin")
        add_user("Rohan Student", "student@college.com", "student123", "student")

        f1 = add_user("Prof. Sharma", "sharma@college.com", "faculty123", "faculty")
        f2 = add_user("Prof. Patil", "patil@college.com", "faculty123", "faculty")
        fid1 = db.execute("INSERT INTO faculty (user_id,department,status) VALUES (?,?,?)",
                          (f1, "MCA", "Available")).lastrowid
        fid2 = db.execute("INSERT INTO faculty (user_id,department,status) VALUES (?,?,?)",
                          (f2, "MCA", "Busy")).lastrowid

        db.executemany(
            "INSERT INTO timetable (faculty_id,subject,class_name,room,day,start_time,end_time) "
            "VALUES (?,?,?,?,?,?,?)",
            [(fid1, "Python", "MCA-I C", "Room 101", "Monday", "10:00", "11:00"),
             (fid1, "DBMS", "MCA-I C", "Room 101", "Tuesday", "11:00", "12:00"),
             (fid2, "Java", "MCA-I C", "Room 102", "Monday", "11:00", "12:00")])

        db.execute("INSERT INTO announcements (title,message) VALUES (?,?)",
                   ("Welcome", "Faculty Availability & Lecture Management System is live."))

    if not events_existed and db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0:
        admin_row = db.execute("SELECT id FROM users WHERE role='admin' LIMIT 1").fetchone()
        creator_id = admin_row[0] if admin_row else None
        today = date.today()
        sample_events = [
            (
                "AI & Cloud Career Readiness",
                "Guest Lecture",
                (today + timedelta(days=2)).isoformat(),
                "11:00",
                "13:00",
                "Seminar Hall A",
                "Ms. Priya Kulkarni (Cloud Architect)",
                "Interactive guest session on industry skills, resumes, and live Q&A for MCA students.",
                creator_id,
            ),
            (
                "MCA Mini-Hackathon 2026",
                "Hackathon",
                (today + timedelta(days=6)).isoformat(),
                "09:30",
                "16:30",
                "Computer Lab 1 & 2",
                "Department Innovation Cell",
                "Team-based 6-hour coding sprint focused on campus utility web apps.",
                creator_id,
            ),
            (
                "Campus Placement Prep Drive",
                "Placement Drive",
                (today + timedelta(days=10)).isoformat(),
                "10:00",
                "14:00",
                "Auditorium",
                "Training & Placement Cell",
                "Mock aptitude test and technical interview briefing for final-year students.",
                creator_id,
            ),
        ]
        db.executemany(
            "INSERT INTO events (title,category,event_date,start_time,end_time,venue,speaker,description,created_by) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            sample_events,
        )

    db.commit()
    db.close()


if __name__ == "__main__":
    init_db()
    print("Database ready.")
