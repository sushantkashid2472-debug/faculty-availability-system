import hashlib
import os
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta
from functools import wraps
from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from database import DB, init_db

# macOS system Python 3.9 (LibreSSL) lacks hashlib.scrypt; polyfill via cryptography
if not hasattr(hashlib, "scrypt"):
    try:
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt as _CryptoScrypt

        def _scrypt_compat(password, *, salt, n, r, p, maxmem=0, dklen=64):
            kdf = _CryptoScrypt(salt=salt, length=dklen, n=n, r=r, p=p)
            return kdf.derive(password)

        hashlib.scrypt = _scrypt_compat
    except ImportError:
        pass

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-faculty-portal-secret-change-me")

# Always run: creates/migrates any missing tables or columns without deleting data
init_db()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_ATTEMPTS = 5          # wrong passwords allowed
LOCK_SECONDS = 300        # lock time (5 minutes)
RESET_EXPIRY_MINUTES = 15
failed_logins = {}        # email -> {"count": n, "locked_until": timestamp}

DAYS_OF_WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
FACULTY_STATUSES = ("Available", "Busy", "On Leave")
EVENT_CATEGORIES = (
    "Seminar",
    "Guest Lecture",
    "Hackathon",
    "Placement Drive",
    "Workshop",
    "Other",
)


# ---------- database helpers ----------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------- validation & token helpers ----------
def _validate_password(password):
    if not password:
        return "Password is required."
    if not password.strip():
        return "Password cannot be only spaces."
    if len(password) < 6:
        return "Password must be at least 6 characters."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    return None


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _parse_time_range(start_time, end_time):
    try:
        t1 = datetime.strptime(start_time, "%H:%M")
        t2 = datetime.strptime(end_time, "%H:%M")
    except ValueError:
        return False, "Invalid time format."
    if t2 <= t1:
        return False, "'End time' must be after 'Start time'."
    return True, None


def _find_timetable_clash(db, faculty_id, day, start_time, end_time, room, exclude_id=None):
    """Check whether a faculty member or room already has an overlapping lecture."""
    params_fac = [faculty_id, day, end_time, start_time]
    extra = ""
    if exclude_id is not None:
        extra = " AND t.id != ?"
        params_fac.append(exclude_id)

    fac_clash = db.execute(
        f"SELECT t.subject, t.start_time, t.end_time, u.name AS faculty_name "
        f"FROM timetable t JOIN faculty f ON f.id = t.faculty_id JOIN users u ON u.id = f.user_id "
        f"WHERE t.faculty_id = ? AND t.day = ? AND t.start_time < ? AND t.end_time > ?{extra}",
        params_fac,
    ).fetchone()
    if fac_clash:
        return (
            f"Schedule clash: {fac_clash['faculty_name']} already teaches "
            f"{fac_clash['subject']} ({fac_clash['start_time']}–{fac_clash['end_time']}) on {day}."
        )

    params_room = [room.strip(), day, end_time, start_time]
    if exclude_id is not None:
        params_room.append(exclude_id)

    room_clash = db.execute(
        f"SELECT t.subject, t.class_name, t.start_time, t.end_time, t.room "
        f"FROM timetable t "
        f"WHERE LOWER(TRIM(t.room)) = LOWER(TRIM(?)) AND t.day = ? "
        f"AND t.start_time < ? AND t.end_time > ?{extra}",
        params_room,
    ).fetchone()
    if room_clash:
        return (
            f"Room clash: {room_clash['room']} is booked for {room_clash['subject']} "
            f"({room_clash['class_name']}, {room_clash['start_time']}–{room_clash['end_time']}) on {day}."
        )
    return None


@app.context_processor
def inject_globals():
    now = datetime.now()
    hour = now.hour
    greeting = "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")
    admin_pending = 0
    if session.get("role") == "admin":
        db = get_db()
        admin_pending = (
            db.execute("SELECT COUNT(*) FROM leaves WHERE status='Pending'").fetchone()[0]
            + db.execute("SELECT COUNT(*) FROM reschedule_requests WHERE status='Pending'").fetchone()[0]
        )
    return {
        "today_iso": date.today().isoformat(),
        "today_weekday": now.strftime("%A"),
        "today_pretty": now.strftime("%a, %d %b %Y"),
        "greeting": greeting,
        "admin_pending_count": admin_pending,
    }


# ---------- role protection ----------
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") != role:
                flash("Please log in with the correct account.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


# ---------- login / logout / forgot & reset password ----------
@app.route("/")
def home():
    role = session.get("role")
    if role in ("admin", "faculty", "student"):
        return redirect(url_for(role))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and session.get("role") in ("admin", "faculty", "student"):
        return redirect(url_for(session["role"]))

    errors = {}
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email:
            errors["email"] = "Email address is required."
        elif len(email) > 100 or not EMAIL_RE.match(email):
            errors["email"] = "Enter a valid email address (e.g. name@college.com)."

        pw_err = _validate_password(password)
        if pw_err:
            errors["password"] = pw_err

        if errors:
            flash("Please fix the highlighted fields.", "error")
            return render_template("login.html", errors=errors, email_val=email)

        info = failed_logins.get(email, {"count": 0, "locked_until": 0})
        if info["locked_until"] > time.time():
            mins = int((info["locked_until"] - time.time()) // 60) + 1
            flash(f"Too many wrong attempts. Try again after {mins} minute(s).", "error")
            return render_template("login.html", errors=errors, email_val=email)

        user = get_db().execute(
            "SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        if user and check_password_hash(user["password"], password):
            failed_logins.pop(email, None)
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            return redirect(url_for(user["role"]))

        info["count"] += 1
        if info["count"] >= MAX_ATTEMPTS:
            info = {"count": 0, "locked_until": time.time() + LOCK_SECONDS}
            flash("Too many wrong attempts. Account locked for 5 minutes.", "error")
        else:
            left = MAX_ATTEMPTS - info["count"]
            flash(f"Wrong email or password. {left} attempt(s) left.", "error")
        failed_logins[email] = info
        errors["password"] = "Invalid email or password."
    return render_template("login.html", errors=errors, email_val=email)


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if session.get("role") in ("admin", "faculty", "student"):
        return redirect(url_for(session["role"]))

    errors = {}
    email = ""
    demo_reset = None

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not email:
            errors["email"] = "Email address is required."
        elif len(email) > 100 or not EMAIL_RE.match(email):
            errors["email"] = "Enter a valid email address (e.g. name@college.com)."

        if not errors:
            db = get_db()
            user = db.execute("SELECT id, name, email FROM users WHERE email = ?", (email,)).fetchone()
            if not user:
                errors["email"] = "No account found with that email address."
                flash("We couldn't find an account matching that email.", "error")
            else:
                token = secrets.token_urlsafe(32)
                otp_code = f"{secrets.randbelow(1000000):06d}"
                expires_at = (datetime.utcnow() + timedelta(minutes=RESET_EXPIRY_MINUTES)).isoformat()

                db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ? AND used = 0", (user["id"],))
                db.execute(
                    "INSERT INTO password_resets (user_id, token_hash, otp_code, expires_at) VALUES (?,?,?,?)",
                    (user["id"], _hash_token(token), otp_code, expires_at),
                )
                db.commit()

                demo_reset = {
                    "name": user["name"],
                    "email": user["email"],
                    "otp": otp_code,
                    "expires_mins": RESET_EXPIRY_MINUTES,
                    "reset_url": url_for("reset_password", token=token),
                }
                flash("Password reset link and 6-digit verification code generated.", "ok")

    return render_template("forgot_password.html", errors=errors, email_val=email, demo_reset=demo_reset)


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") in ("admin", "faculty", "student"):
        return redirect(url_for(session["role"]))

    token = request.values.get("token", "").strip()
    email = request.values.get("email", "").strip().lower()
    otp_code = request.values.get("otp_code", "").strip()
    errors = {}

    db = get_db()
    now_iso = datetime.utcnow().isoformat()
    reset_row = None

    if token:
        reset_row = db.execute(
            "SELECT pr.*, u.email, u.name FROM password_resets pr "
            "JOIN users u ON u.id = pr.user_id "
            "WHERE pr.token_hash = ? AND pr.used = 0 AND pr.expires_at > ?",
            (_hash_token(token), now_iso),
        ).fetchone()
        if request.method == "GET" and not reset_row:
            flash("This reset link is invalid or has expired. Request a new one below.", "error")
            return redirect(url_for("forgot_password"))

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not token:
            if not email or not EMAIL_RE.match(email):
                errors["email"] = "Enter your registered email address."
            if not otp_code or len(otp_code) != 6 or not otp_code.isdigit():
                errors["otp_code"] = "Enter the 6-digit verification code."
            if not errors.get("email") and not errors.get("otp_code"):
                reset_row = db.execute(
                    "SELECT pr.*, u.email, u.name FROM password_resets pr "
                    "JOIN users u ON u.id = pr.user_id "
                    "WHERE u.email = ? AND pr.otp_code = ? AND pr.used = 0 AND pr.expires_at > ? "
                    "ORDER BY pr.id DESC LIMIT 1",
                    (email, otp_code, now_iso),
                ).fetchone()
                if not reset_row:
                    errors["otp_code"] = "Invalid or expired verification code."
        elif not reset_row:
            flash("This reset link is invalid or has expired. Please request a new one.", "error")
            return redirect(url_for("forgot_password"))

        pw_err = _validate_password(password)
        if pw_err:
            errors["password"] = pw_err
        if not confirm_password:
            errors["confirm_password"] = "Please confirm your new password."
        elif password != confirm_password:
            errors["confirm_password"] = "Passwords do not match."

        if errors:
            flash("Please fix the highlighted fields.", "error")
            return render_template(
                "reset_password.html",
                token=token,
                email_val=email or (reset_row["email"] if reset_row else ""),
                otp_val=otp_code,
                reset_user=reset_row,
                errors=errors,
            )

        db.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (generate_password_hash(password), reset_row["user_id"]),
        )
        db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ?", (reset_row["user_id"],))
        db.commit()
        failed_logins.pop(reset_row["email"], None)

        flash("Password reset successfully! Log in with your new password.", "ok")
        return redirect(url_for("login"))

    return render_template(
        "reset_password.html",
        token=token,
        email_val=email or (reset_row["email"] if reset_row else ""),
        otp_val=otp_code,
        reset_user=reset_row,
        errors=errors,
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- profile & password management ----------
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    user = db.execute("SELECT id, name, email, role FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    fac = db.execute("SELECT * FROM faculty WHERE user_id = ?", (session["user_id"],)).fetchone()

    if request.method == "POST":
        current_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        full_user = db.execute("SELECT password FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        if not check_password_hash(full_user["password"], current_pw):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("profile"))

        pw_err = _validate_password(new_pw)
        if pw_err:
            flash(pw_err, "error")
            return redirect(url_for("profile"))
        if new_pw != confirm_pw:
            flash("New passwords do not match.", "error")
            return redirect(url_for("profile"))

        db.execute("UPDATE users SET password = ? WHERE id = ?", (generate_password_hash(new_pw), session["user_id"]))
        db.commit()
        flash("Your password has been updated.", "ok")
        return redirect(url_for("profile"))

    stats = {
        "leaves": db.execute("SELECT COUNT(*) FROM leaves WHERE user_id = ?", (session["user_id"],)).fetchone()[0],
        "rsvps": db.execute("SELECT COUNT(*) FROM event_rsvps WHERE user_id = ?", (session["user_id"],)).fetchone()[0],
    }
    return render_template("profile.html", user=user, faculty_profile=fac, stats=stats)


# ---------- leave (shared by student + faculty) ----------
def my_leaves():
    return get_db().execute(
        "SELECT * FROM leaves WHERE user_id = ? ORDER BY id DESC",
        (session["user_id"],)).fetchall()


def save_leave(back_endpoint):
    """Validate the leave form and store it as Pending."""
    leave_date = request.form.get("leave_date", "").strip()
    from_time = request.form.get("from_time", "").strip()
    to_time = request.form.get("to_time", "").strip()
    reason = request.form.get("reason", "").strip()

    if not (leave_date and from_time and to_time and reason):
        flash("Fill in date, from time, to time and reason.", "error")
        return redirect(url_for(back_endpoint))

    try:
        d = datetime.strptime(leave_date, "%Y-%m-%d").date()
        t1 = datetime.strptime(from_time, "%H:%M")
        t2 = datetime.strptime(to_time, "%H:%M")
    except ValueError:
        flash("Invalid date or time.", "error")
        return redirect(url_for(back_endpoint))

    if d < date.today():
        flash("You cannot apply leave for a past date.", "error")
        return redirect(url_for(back_endpoint))
    if d > date.today() + timedelta(days=180):
        flash("Leave date is too far ahead (max 6 months).", "error")
        return redirect(url_for(back_endpoint))
    if t2 <= t1:
        flash("'To time' must be after 'From time'.", "error")
        return redirect(url_for(back_endpoint))
    if len(reason) < 5 or len(reason) > 300:
        flash("Reason must be 5 to 300 characters.", "error")
        return redirect(url_for(back_endpoint))

    db = get_db()
    clash = db.execute(
        "SELECT 1 FROM leaves WHERE user_id=? AND leave_date=? AND status!='Rejected' "
        "AND from_time < ? AND to_time > ?",
        (session["user_id"], leave_date, to_time, from_time)).fetchone()
    if clash:
        flash("You already have a leave request for this date and time.", "error")
        return redirect(url_for(back_endpoint))

    db.execute(
        "INSERT INTO leaves (user_id,day,leave_date,from_time,to_time,reason) "
        "VALUES (?,?,?,?,?,?)",
        (session["user_id"], d.strftime("%A"), leave_date, from_time, to_time, reason))
    db.commit()
    flash("Leave request sent to HOD.", "ok")
    return redirect(url_for(back_endpoint))


# ---------- shared data helpers ----------
def get_events(upcoming_only=False, limit=None):
    uid = session.get("user_id", -1)
    where = "WHERE e.event_date >= ?" if upcoming_only else ""
    params = [uid]
    if upcoming_only:
        params.append(date.today().isoformat())
    limit_sql = f"LIMIT {int(limit)}" if limit else ""

    rows = get_db().execute(
        f"SELECT e.*, u.name AS creator_name, "
        f"(SELECT COUNT(*) FROM event_rsvps r WHERE r.event_id = e.id) AS rsvp_count, "
        f"EXISTS(SELECT 1 FROM event_rsvps r WHERE r.event_id = e.id AND r.user_id = ?) AS going "
        f"FROM events e LEFT JOIN users u ON u.id = e.created_by "
        f"{where} ORDER BY e.event_date ASC, e.start_time ASC {limit_sql}",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_announcements(limit=6):
    return get_db().execute(
        "SELECT * FROM announcements ORDER BY id DESC LIMIT ?", (int(limit),)
    ).fetchall()


def get_ordered_lectures(faculty_id=None):
    day_order = (
        "CASE t.day WHEN 'Monday' THEN 1 WHEN 'Tuesday' THEN 2 WHEN 'Wednesday' THEN 3 "
        "WHEN 'Thursday' THEN 4 WHEN 'Friday' THEN 5 WHEN 'Saturday' THEN 6 ELSE 7 END"
    )
    where = "WHERE t.faculty_id = ?" if faculty_id is not None else ""
    params = (faculty_id,) if faculty_id is not None else ()
    return get_db().execute(
        f"SELECT t.*, u.name AS faculty_name, f.department, f.status AS faculty_status "
        f"FROM timetable t "
        f"JOIN faculty f ON f.id = t.faculty_id "
        f"JOIN users u ON u.id = f.user_id "
        f"{where} "
        f"ORDER BY {day_order}, t.start_time",
        params,
    ).fetchall()


# ---------- admin ----------
@app.route("/admin")
@role_required("admin")
def admin():
    db = get_db()
    today_iso = date.today().isoformat()
    stats = {
        "faculty": db.execute("SELECT COUNT(*) FROM faculty").fetchone()[0],
        "students": db.execute("SELECT COUNT(*) FROM users WHERE role='student'").fetchone()[0],
        "lectures": db.execute("SELECT COUNT(*) FROM timetable").fetchone()[0],
        "pending": db.execute("SELECT COUNT(*) FROM leaves WHERE status='Pending'").fetchone()[0],
        "reschedules": db.execute("SELECT COUNT(*) FROM reschedule_requests WHERE status='Pending'").fetchone()[0],
        "events": db.execute("SELECT COUNT(*) FROM events WHERE event_date >= ?", (today_iso,)).fetchone()[0],
    }
    faculty_rows = db.execute(
        "SELECT f.id, u.id AS user_id, u.name, u.email, f.department, f.status "
        "FROM faculty f JOIN users u ON u.id = f.user_id ORDER BY u.name").fetchall()
    students = db.execute(
        "SELECT id, name, email FROM users WHERE role='student' ORDER BY name").fetchall()
    pending = db.execute(
        "SELECT l.*, u.name, u.role FROM leaves l JOIN users u ON u.id = l.user_id "
        "WHERE l.status='Pending' ORDER BY l.leave_date, l.from_time").fetchall()
    history = db.execute(
        "SELECT l.*, u.name, u.role FROM leaves l JOIN users u ON u.id = l.user_id "
        "WHERE l.status!='Pending' ORDER BY l.id DESC LIMIT 20").fetchall()
    reschedule_pending = db.execute(
        "SELECT rr.*, t.subject, t.class_name, t.day AS old_day, t.start_time AS old_start, "
        "t.end_time AS old_end, t.room AS old_room, u.name AS faculty_name "
        "FROM reschedule_requests rr "
        "JOIN timetable t ON t.id = rr.timetable_id "
        "JOIN faculty f ON f.id = t.faculty_id "
        "JOIN users u ON u.id = f.user_id "
        "WHERE rr.status='Pending' ORDER BY rr.id DESC"
    ).fetchall()
    return render_template(
        "admin.html",
        stats=stats,
        faculty=faculty_rows,
        students=students,
        pending=pending,
        history=history,
        reschedule_pending=reschedule_pending,
        notices=get_announcements(limit=6),
        statuses=FACULTY_STATUSES,
        upcoming_events=get_events(upcoming_only=True, limit=3),
    )


@app.route("/admin/leave/<int:leave_id>/<action>", methods=["POST"])
@role_required("admin")
def decide_leave(leave_id, action):
    if action not in ("approve", "reject"):
        flash("Invalid action.", "error")
        return redirect(url_for("admin"))

    db = get_db()
    leave = db.execute("SELECT * FROM leaves WHERE id = ?", (leave_id,)).fetchone()
    if not leave or leave["status"] != "Pending":
        flash("This request is already handled or does not exist.", "error")
        return redirect(url_for("admin"))

    new_status = "Approved" if action == "approve" else "Rejected"
    remark = request.form.get("remark", "").strip()[:200]
    db.execute("UPDATE leaves SET status = ?, hod_remark = ? WHERE id = ?",
               (new_status, remark, leave_id))

    if new_status == "Approved" and leave["leave_date"] == date.today().isoformat():
        db.execute("UPDATE faculty SET status='On Leave' WHERE user_id = ?",
                   (leave["user_id"],))
    db.commit()
    flash(f"Leave {new_status.lower()}.", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/reschedule/<int:req_id>/<action>", methods=["POST"])
@role_required("admin")
def decide_reschedule(req_id, action):
    if action not in ("approve", "reject"):
        flash("Invalid action.", "error")
        return redirect(url_for("admin"))

    db = get_db()
    req_row = db.execute(
        "SELECT rr.*, t.faculty_id, t.room AS current_room "
        "FROM reschedule_requests rr JOIN timetable t ON t.id = rr.timetable_id "
        "WHERE rr.id = ?",
        (req_id,),
    ).fetchone()
    if not req_row or req_row["status"] != "Pending":
        flash("Reschedule request is already handled or missing.", "error")
        return redirect(url_for("admin"))

    remark = request.form.get("remark", "").strip()[:200]
    if action == "approve":
        target_day = req_row["new_day"]
        target_start = req_row["new_start_time"]
        target_end = req_row["new_end_time"]
        target_room = req_row["new_room"] or req_row["current_room"]

        if target_day and target_start and target_end:
            clash = _find_timetable_clash(
                db,
                req_row["faculty_id"],
                target_day,
                target_start,
                target_end,
                target_room,
                exclude_id=req_row["timetable_id"],
            )
            if clash:
                flash(f"Cannot approve: {clash}", "error")
                return redirect(url_for("admin"))

            db.execute(
                "UPDATE timetable SET day = ?, start_time = ?, end_time = ?, room = ? WHERE id = ?",
                (target_day, target_start, target_end, target_room, req_row["timetable_id"]),
            )
        db.execute(
            "UPDATE reschedule_requests SET status = 'Approved', hod_remark = ? WHERE id = ?",
            (remark, req_id),
        )
        db.commit()
        flash("Lecture reschedule approved and timetable updated.", "ok")
    else:
        db.execute(
            "UPDATE reschedule_requests SET status = 'Rejected', hod_remark = ? WHERE id = ?",
            (remark, req_id),
        )
        db.commit()
        flash("Lecture reschedule rejected.", "ok")

    return redirect(request.referrer or url_for("admin"))


@app.route("/admin/add_faculty", methods=["POST"])
@role_required("admin")
def add_faculty():
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    department = request.form.get("department", "").strip()

    if not (name and email and password and department):
        flash("Fill in every field.", "error")
        return redirect(url_for("admin"))
    if not EMAIL_RE.match(email):
        flash("Enter a valid email address.", "error")
        return redirect(url_for("admin"))
    pw_err = _validate_password(password)
    if pw_err:
        flash(pw_err, "error")
        return redirect(url_for("admin"))

    db = get_db()
    try:
        uid = db.execute(
            "INSERT INTO users (name,email,password,role) VALUES (?,?,?,'faculty')",
            (name[:80], email[:100], generate_password_hash(password))).lastrowid
        db.execute("INSERT INTO faculty (user_id,department) VALUES (?,?)",
                   (uid, department[:60]))
        db.commit()
        flash(f"{name} added as faculty.", "ok")
    except sqlite3.IntegrityError:
        flash("That email is already registered.", "error")
    return redirect(url_for("admin"))


@app.route("/admin/add_student", methods=["POST"])
@role_required("admin")
def add_student():
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not (name and email and password):
        flash("Fill in student name, email, and password.", "error")
        return redirect(url_for("admin"))
    if not EMAIL_RE.match(email):
        flash("Enter a valid student email address.", "error")
        return redirect(url_for("admin"))
    pw_err = _validate_password(password)
    if pw_err:
        flash(pw_err, "error")
        return redirect(url_for("admin"))

    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (name,email,password,role) VALUES (?,?,?,'student')",
            (name[:80], email[:100], generate_password_hash(password)),
        )
        db.commit()
        flash(f"{name} registered as student.", "ok")
    except sqlite3.IntegrityError:
        flash("That email is already registered.", "error")
    return redirect(url_for("admin"))


@app.route("/admin/faculty/<int:faculty_id>/status", methods=["POST"])
@role_required("admin")
def admin_update_faculty_status(faculty_id):
    status = request.form.get("status", "").strip()
    if status not in FACULTY_STATUSES:
        flash("Invalid faculty status.", "error")
        return redirect(url_for("admin"))
    db = get_db()
    db.execute("UPDATE faculty SET status = ? WHERE id = ?", (status, faculty_id))
    db.commit()
    flash("Faculty availability updated.", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/user/<int:user_id>/delete", methods=["POST"])
@role_required("admin")
def delete_user(user_id):
    if user_id == session.get("user_id"):
        flash("You cannot delete your own active account.", "error")
        return redirect(url_for("admin"))
    db = get_db()
    target = db.execute("SELECT name, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not target:
        flash("User not found.", "error")
        return redirect(url_for("admin"))
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    flash(f"Removed {target['name']} ({target['role']}).", "ok")
    return redirect(url_for("admin"))


# ---------- announcements ----------
@app.route("/announcements/add", methods=["POST"])
@login_required
def add_announcement():
    if session.get("role") not in ("admin", "faculty"):
        flash("Only HOD or faculty can post announcements.", "error")
        return redirect(request.referrer or url_for("home"))

    title = request.form.get("title", "").strip()[:120]
    message = request.form.get("message", "").strip()[:500]
    if not (title and message):
        flash("Provide both announcement title and message.", "error")
        return redirect(request.referrer or url_for("home"))

    db = get_db()
    db.execute(
        "INSERT INTO announcements (title, message, author_name) VALUES (?,?,?)",
        (title, message, session["name"]),
    )
    db.commit()
    flash("Announcement published.", "ok")
    return redirect(request.referrer or url_for("home"))


@app.route("/announcements/<int:ann_id>/delete", methods=["POST"])
@role_required("admin")
def delete_announcement(ann_id):
    db = get_db()
    db.execute("DELETE FROM announcements WHERE id = ?", (ann_id,))
    db.commit()
    flash("Announcement removed.", "ok")
    return redirect(request.referrer or url_for("admin"))


# ---------- timetable management ----------
@app.route("/timetable")
@login_required
def timetable():
    db = get_db()
    lectures = get_ordered_lectures()
    grouped = {d: [] for d in DAYS_OF_WEEK}
    for row in lectures:
        if row["day"] in grouped:
            grouped[row["day"]].append(row)

    faculty_list = db.execute(
        "SELECT f.id, u.name, f.department, f.status "
        "FROM faculty f JOIN users u ON u.id = f.user_id ORDER BY u.name"
    ).fetchall()

    my_fac = None
    reschedules = []
    if session.get("role") == "faculty":
        my_fac = current_faculty()
        reschedules = db.execute(
            "SELECT rr.*, t.subject, t.class_name, t.day AS old_day, t.start_time AS old_start, "
            "t.end_time AS old_end, t.room AS old_room "
            "FROM reschedule_requests rr "
            "JOIN timetable t ON t.id = rr.timetable_id "
            "WHERE t.faculty_id = ? ORDER BY rr.id DESC",
            (my_fac["id"],),
        ).fetchall()
    elif session.get("role") == "admin":
        reschedules = db.execute(
            "SELECT rr.*, t.subject, t.class_name, t.day AS old_day, t.start_time AS old_start, "
            "t.end_time AS old_end, t.room AS old_room, u.name AS faculty_name "
            "FROM reschedule_requests rr "
            "JOIN timetable t ON t.id = rr.timetable_id "
            "JOIN faculty f ON f.id = t.faculty_id "
            "JOIN users u ON u.id = f.user_id "
            "ORDER BY rr.id DESC LIMIT 20"
        ).fetchall()

    return render_template(
        "timetable.html",
        lectures=lectures,
        grouped=grouped,
        days=DAYS_OF_WEEK,
        faculty_list=faculty_list,
        my_fac=my_fac,
        reschedules=reschedules,
    )


@app.route("/timetable/add", methods=["POST"])
@role_required("admin")
def add_timetable_slot():
    faculty_id = request.form.get("faculty_id", type=int)
    subject = request.form.get("subject", "").strip()[:80]
    class_name = request.form.get("class_name", "").strip()[:60]
    room = request.form.get("room", "").strip()[:50]
    day = request.form.get("day", "").strip()
    start_time = request.form.get("start_time", "").strip()
    end_time = request.form.get("end_time", "").strip()

    if not (faculty_id and subject and class_name and room and day in DAYS_OF_WEEK and start_time and end_time):
        flash("Complete every lecture slot field accurately.", "error")
        return redirect(url_for("timetable"))

    ok, err = _parse_time_range(start_time, end_time)
    if not ok:
        flash(err, "error")
        return redirect(url_for("timetable"))

    db = get_db()
    fac = db.execute("SELECT id FROM faculty WHERE id = ?", (faculty_id,)).fetchone()
    if not fac:
        flash("Selected faculty member does not exist.", "error")
        return redirect(url_for("timetable"))

    clash = _find_timetable_clash(db, faculty_id, day, start_time, end_time, room)
    if clash:
        flash(clash, "error")
        return redirect(url_for("timetable"))

    db.execute(
        "INSERT INTO timetable (faculty_id, subject, class_name, room, day, start_time, end_time) "
        "VALUES (?,?,?,?,?,?,?)",
        (faculty_id, subject, class_name, room, day, start_time, end_time),
    )
    db.commit()
    flash(f"Scheduled {subject} ({day} {start_time}–{end_time}).", "ok")
    return redirect(url_for("timetable"))


@app.route("/timetable/<int:slot_id>/edit", methods=["POST"])
@role_required("admin")
def edit_timetable_slot(slot_id):
    faculty_id = request.form.get("faculty_id", type=int)
    subject = request.form.get("subject", "").strip()[:80]
    class_name = request.form.get("class_name", "").strip()[:60]
    room = request.form.get("room", "").strip()[:50]
    day = request.form.get("day", "").strip()
    start_time = request.form.get("start_time", "").strip()
    end_time = request.form.get("end_time", "").strip()

    if not (faculty_id and subject and class_name and room and day in DAYS_OF_WEEK and start_time and end_time):
        flash("Complete every field to update the lecture slot.", "error")
        return redirect(url_for("timetable"))

    ok, err = _parse_time_range(start_time, end_time)
    if not ok:
        flash(err, "error")
        return redirect(url_for("timetable"))

    db = get_db()
    if not db.execute("SELECT 1 FROM timetable WHERE id = ?", (slot_id,)).fetchone():
        flash("Timetable slot not found.", "error")
        return redirect(url_for("timetable"))

    clash = _find_timetable_clash(db, faculty_id, day, start_time, end_time, room, exclude_id=slot_id)
    if clash:
        flash(clash, "error")
        return redirect(url_for("timetable"))

    db.execute(
        "UPDATE timetable SET faculty_id=?, subject=?, class_name=?, room=?, day=?, start_time=?, end_time=? "
        "WHERE id=?",
        (faculty_id, subject, class_name, room, day, start_time, end_time, slot_id),
    )
    db.commit()
    flash("Timetable slot updated.", "ok")
    return redirect(url_for("timetable"))


@app.route("/timetable/<int:slot_id>/delete", methods=["POST"])
@role_required("admin")
def delete_timetable_slot(slot_id):
    db = get_db()
    db.execute("DELETE FROM timetable WHERE id = ?", (slot_id,))
    db.commit()
    flash("Lecture removed from timetable.", "ok")
    return redirect(url_for("timetable"))


@app.route("/timetable/<int:slot_id>/reschedule", methods=["POST"])
@role_required("faculty")
def request_reschedule(slot_id):
    db = get_db()
    me = current_faculty()
    slot = db.execute(
        "SELECT * FROM timetable WHERE id = ? AND faculty_id = ?",
        (slot_id, me["id"]),
    ).fetchone()
    if not slot:
        flash("You can only request reschedules for your own lectures.", "error")
        return redirect(url_for("timetable"))

    new_day = request.form.get("new_day", "").strip()
    new_date = request.form.get("new_date", "").strip()
    new_start = request.form.get("new_start_time", "").strip()
    new_end = request.form.get("new_end_time", "").strip()
    new_room = request.form.get("new_room", "").strip()[:50] or slot["room"]
    reason = request.form.get("reason", "").strip()

    if not (new_day in DAYS_OF_WEEK and new_start and new_end and reason):
        flash("Select new day, start/end times, and reason.", "error")
        return redirect(url_for("timetable"))
    if len(reason) < 5 or len(reason) > 300:
        flash("Reason must be 5 to 300 characters.", "error")
        return redirect(url_for("timetable"))

    ok, err = _parse_time_range(new_start, new_end)
    if not ok:
        flash(err, "error")
        return redirect(url_for("timetable"))

    clash = _find_timetable_clash(db, me["id"], new_day, new_start, new_end, new_room, exclude_id=slot_id)
    if clash:
        flash(f"Proposed time clashes: {clash}", "error")
        return redirect(url_for("timetable"))

    db.execute(
        "INSERT INTO reschedule_requests "
        "(timetable_id, new_date, new_time, new_day, new_start_time, new_end_time, new_room, reason) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (slot_id, new_date or None, f"{new_start} - {new_end}", new_day, new_start, new_end, new_room, reason),
    )
    db.commit()
    flash("Reschedule request sent to HOD for approval.", "ok")
    return redirect(url_for("timetable"))


# ---------- faculty ----------
def current_faculty():
    return get_db().execute(
        "SELECT * FROM faculty WHERE user_id = ?", (session["user_id"],)).fetchone()


@app.route("/faculty")
@role_required("faculty")
def faculty():
    me = current_faculty()
    lectures = get_ordered_lectures(faculty_id=me["id"])
    today_name = datetime.now().strftime("%A")
    todays_lectures = [l for l in lectures if l["day"] == today_name]
    reschedules = get_db().execute(
        "SELECT rr.*, t.subject, t.day AS old_day, t.start_time AS old_start, t.end_time AS old_end "
        "FROM reschedule_requests rr JOIN timetable t ON t.id = rr.timetable_id "
        "WHERE t.faculty_id = ? ORDER BY rr.id DESC LIMIT 6",
        (me["id"],),
    ).fetchall()
    return render_template(
        "faculty.html",
        me=me,
        lectures=lectures,
        todays_lectures=todays_lectures,
        reschedules=reschedules,
        notices=get_announcements(limit=4),
        leaves=my_leaves(),
        today=date.today().isoformat(),
        upcoming_events=get_events(upcoming_only=True, limit=3),
    )


@app.route("/faculty/status", methods=["POST"])
@role_required("faculty")
def update_status():
    status = request.form.get("status", "")
    if status in FACULTY_STATUSES:
        db = get_db()
        db.execute("UPDATE faculty SET status = ? WHERE id = ?",
                   (status, current_faculty()["id"]))
        db.commit()
        flash("Availability updated.", "ok")
    return redirect(url_for("faculty"))


@app.route("/faculty/leave", methods=["POST"])
@role_required("faculty")
def faculty_leave():
    return save_leave("faculty")


# ---------- student ----------
@app.route("/student")
@role_required("student")
def student():
    db = get_db()
    faculty_list = db.execute(
        "SELECT u.name, u.email, f.department, f.status "
        "FROM faculty f JOIN users u ON u.id = f.user_id ORDER BY u.name").fetchall()
    lectures = get_ordered_lectures()
    today_name = datetime.now().strftime("%A")
    todays_lectures = [l for l in lectures if l["day"] == today_name]
    status_counts = {
        "Available": sum(1 for f in faculty_list if f["status"] == "Available"),
        "Busy": sum(1 for f in faculty_list if f["status"] == "Busy"),
        "On Leave": sum(1 for f in faculty_list if f["status"] == "On Leave"),
    }
    return render_template(
        "student.html",
        faculty_list=faculty_list,
        status_counts=status_counts,
        lectures=lectures,
        todays_lectures=todays_lectures,
        notices=get_announcements(limit=5),
        leaves=my_leaves(),
        today=date.today().isoformat(),
        upcoming_events=get_events(upcoming_only=True, limit=3),
    )


@app.route("/student/leave", methods=["POST"])
@role_required("student")
def student_leave():
    return save_leave("student")


# ---------- department event & guest lecture calendar ----------
@app.route("/events")
@login_required
def events():
    all_events = get_events()
    return render_template(
        "events.html",
        events=all_events,
        categories=EVENT_CATEGORIES,
        today=date.today().isoformat(),
    )


@app.route("/events/add", methods=["POST"])
@login_required
def add_event():
    if session.get("role") not in ("admin", "faculty"):
        flash("Only faculty or HOD can schedule events.", "error")
        return redirect(url_for("events"))

    title = request.form.get("title", "").strip()
    category = request.form.get("category", "Seminar").strip()
    event_date = request.form.get("event_date", "").strip()
    start_time = request.form.get("start_time", "").strip()
    end_time = request.form.get("end_time", "").strip()
    venue = request.form.get("venue", "").strip()
    speaker = request.form.get("speaker", "").strip()[:120]
    description = request.form.get("description", "").strip()[:400]

    if not (title and event_date and start_time and end_time and venue):
        flash("Fill in title, date, start time, end time, and venue.", "error")
        return redirect(url_for("events"))
    if category not in EVENT_CATEGORIES:
        flash("Select a valid event category.", "error")
        return redirect(url_for("events"))

    try:
        d = datetime.strptime(event_date, "%Y-%m-%d").date()
        t1 = datetime.strptime(start_time, "%H:%M")
        t2 = datetime.strptime(end_time, "%H:%M")
    except ValueError:
        flash("Invalid date or time format.", "error")
        return redirect(url_for("events"))

    if d < date.today():
        flash("Event date cannot be in the past.", "error")
        return redirect(url_for("events"))
    if t2 <= t1:
        flash("'End time' must be after 'Start time'.", "error")
        return redirect(url_for("events"))

    db = get_db()
    db.execute(
        "INSERT INTO events (title,category,event_date,start_time,end_time,venue,speaker,description,created_by) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (title[:120], category, event_date, start_time, end_time, venue[:120],
         speaker, description, session["user_id"]),
    )
    db.commit()
    flash("Event added to department calendar.", "ok")
    return redirect(url_for("events"))


@app.route("/events/<int:event_id>/rsvp", methods=["POST"])
@login_required
def toggle_rsvp(event_id):
    db = get_db()
    ev = db.execute("SELECT id FROM events WHERE id = ?", (event_id,)).fetchone()
    if not ev:
        flash("Event not found.", "error")
        return redirect(url_for("events"))

    existing = db.execute(
        "SELECT id FROM event_rsvps WHERE event_id = ? AND user_id = ?",
        (event_id, session["user_id"]),
    ).fetchone()
    if existing:
        db.execute("DELETE FROM event_rsvps WHERE id = ?", (existing["id"],))
        flash("Registration cancelled.", "ok")
    else:
        db.execute(
            "INSERT INTO event_rsvps (event_id, user_id) VALUES (?, ?)",
            (event_id, session["user_id"]),
        )
        flash("Registered for event.", "ok")
    db.commit()
    return redirect(request.referrer or url_for("events"))


@app.route("/events/<int:event_id>/delete", methods=["POST"])
@login_required
def delete_event(event_id):
    db = get_db()
    ev = db.execute("SELECT id, created_by FROM events WHERE id = ?", (event_id,)).fetchone()
    if not ev:
        flash("Event not found.", "error")
        return redirect(url_for("events"))

    is_admin = session.get("role") == "admin"
    is_owner_faculty = session.get("role") == "faculty" and ev["created_by"] == session.get("user_id")
    if not (is_admin or is_owner_faculty):
        flash("You do not have permission to delete this event.", "error")
        return redirect(url_for("events"))

    db.execute("DELETE FROM events WHERE id = ?", (event_id,))
    db.commit()
    flash("Event removed from calendar.", "ok")
    return redirect(url_for("events"))


if __name__ == "__main__":
    app.run(debug=True)
