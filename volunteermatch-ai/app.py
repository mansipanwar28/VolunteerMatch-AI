"""VolunteerMatch AI — Flask + SQLite full-stack web application.

Run locally:   python app.py            (http://127.0.0.1:5000)
Production:    gunicorn app:app         (Render free tier, see render.yaml)
"""
import os
import sqlite3
from datetime import date, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from matching import compatibility, rank_opportunities

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "volunteermatch.db"))

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")

CATEGORIES = ["Education", "Environment", "Health", "Food & Hunger",
              "Animal Welfare", "Community", "Technology", "Disaster Relief"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = [dict(r) for r in cur.fetchall()]
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('volunteer','ngo')),
    org_name TEXT DEFAULT '',
    skills TEXT DEFAULT '',
    interests TEXT DEFAULT '',
    availability_days TEXT DEFAULT '',
    availability_time TEXT DEFAULT 'Any',
    experience_years INTEGER DEFAULT 0,
    location TEXT DEFAULT '',
    preferences TEXT DEFAULT '',
    bio TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ngo_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    required_skills TEXT DEFAULT '',
    date TEXT NOT NULL,
    time TEXT DEFAULT '',
    location TEXT DEFAULT '',
    volunteers_needed INTEGER DEFAULT 10,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    volunteer_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','rejected')),
    applied_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (opportunity_id, volunteer_id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    volunteer_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    volunteer_id INTEGER NOT NULL REFERENCES users(id),
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (opportunity_id, volunteer_id)
);
"""


def _future(days):
    return (date.today() + timedelta(days=days)).isoformat()


def seed():
    """Create schema and demo data on first run (safe to call every boot)."""
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()
    if query("SELECT COUNT(*) AS n FROM users", one=True)["n"]:
        return

    def add_user(name, email, password, role, **kw):
        cols = ["name", "email", "password_hash", "role"] + list(kw)
        vals = [name, email, generate_password_hash(password), role] + list(kw.values())
        return execute(
            f"INSERT INTO users ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)

    # Demo accounts (documented in README)
    add_user("Demo Volunteer", "volunteer@demo.com", "volunteer123", "volunteer",
             skills="Teaching, Communication, Event Management",
             interests="Education, Community",
             availability_days="Saturday,Sunday", availability_time="Morning",
             experience_years=1, location="Ghaziabad",
             preferences="Weekend drives near home",
             bio="B.Tech student who loves teaching kids on weekends.")
    demo_ngo = add_user("Demo NGO", "ngo@demo.com", "ngo123", "ngo",
                        org_name="Seva Foundation", location="Ghaziabad",
                        bio="Community service across Ghaziabad and Delhi NCR.")

    ngos = {}
    for org, city in [("Udaan Trust", "Delhi"), ("Green Earth Society", "Noida"),
                      ("Annapurna Seva", "Ghaziabad"), ("Paws & Care", "Delhi"),
                      ("Digital India Volunteers", "Online")]:
        ngos[org] = add_user(org, org.lower().replace(" ", "").replace("&", "and") + "@demo.com",
                             "ngo123", "ngo", org_name=org, location=city)

    opps = [
        (demo_ngo, "Weekend Teaching for Underprivileged Kids",
         "Teach Maths and English to Class 6-8 students at our community centre. Study material provided.",
         "Education", "Teaching, Communication", _future(5), "Morning 10 AM - 1 PM", "Ghaziabad", 15),
        (ngos["Green Earth Society"], "Tree Plantation Drive",
         "Plant 500 saplings along the Hindon river bank. Gloves and refreshments provided.",
         "Environment", "Event Management, Teamwork", _future(6), "Morning 7 AM - 11 AM", "Noida", 40),
        (ngos["Annapurna Seva"], "Community Kitchen - Food Distribution",
         "Help cook and distribute free meals to 300 people. No experience needed, just bring a smile.",
         "Food & Hunger", "Cooking, Teamwork", _future(3), "Morning 9 AM - 2 PM", "Ghaziabad", 20),
        (ngos["Udaan Trust"], "Blood Donation Camp Support",
         "Manage registrations, donor care and refreshments at our monthly blood donation camp.",
         "Health", "Communication, First Aid, Event Management", _future(12),
         "Morning 9 AM - 4 PM", "Delhi", 12),
        (ngos["Paws & Care"], "Street Dog Feeding & Vaccination Drive",
         "Feed street dogs and assist vets during the anti-rabies vaccination round.",
         "Animal Welfare", "Animal Handling, Teamwork", _future(7),
         "Evening 4 PM - 7 PM", "Delhi", 10),
        (ngos["Digital India Volunteers"], "Digital Literacy for Senior Citizens",
         "Teach senior citizens smartphone basics, UPI payments and online safety over video calls.",
         "Technology", "Teaching, Communication, Computer", _future(4),
         "Evening 5 PM - 7 PM", "Online", 25),
        (demo_ngo, "Old Age Home Visit & Activities",
         "Spend time with elders, organise games, music and a small health check-up camp.",
         "Community", "Communication, Event Management", _future(13),
         "Morning 10 AM - 1 PM", "Ghaziabad", 10),
        (ngos["Green Earth Society"], "Yamuna Cleanliness Drive",
         "River bank clean-up with segregation of plastic waste for recycling.",
         "Environment", "Teamwork", _future(20), "Morning 6 AM - 10 AM", "Delhi", 50),
        (ngos["Udaan Trust"], "Career Mentoring for Class 12 Students",
         "Guide students on college choices, entrance exams and career paths. Graduates preferred.",
         "Education", "Mentoring, Communication, Teaching", _future(9),
         "Afternoon 2 PM - 5 PM", "Delhi", 8),
        (ngos["Annapurna Seva"], "Winter Clothes Collection & Distribution",
         "Collect, sort and distribute warm clothes in slum clusters before winter peaks.",
         "Community", "Event Management, Teamwork, Driving", _future(16),
         "Morning 9 AM - 1 PM", "Ghaziabad", 18),
    ]
    for ngo_id, title, desc, cat, skills, dt, tm, loc, needed in opps:
        execute("INSERT INTO opportunities (ngo_id,title,description,category,"
                "required_skills,date,time,location,volunteers_needed) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (ngo_id, title, desc, cat, skills, dt, tm, loc, needed))


with app.app_context():
    seed()


# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------
def current_user():
    uid = session.get("user_id")
    return query("SELECT * FROM users WHERE id=?", (uid,), one=True) if uid else None


@app.context_processor
def inject_user():
    return {"user": current_user(), "categories": CATEGORIES, "days": DAYS}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in first.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def role_required(role):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user()["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return deco


OPP_SELECT = ("SELECT o.*, u.org_name, u.name AS ngo_name, "
              "(SELECT COUNT(*) FROM applications a WHERE a.opportunity_id=o.id "
              " AND a.status='accepted') AS accepted_count "
              "FROM opportunities o JOIN users u ON u.id=o.ngo_id")


def get_opportunity(opp_id):
    opp = query(OPP_SELECT + " WHERE o.id=?", (opp_id,), one=True)
    if not opp:
        abort(404)
    return opp


def with_scores(opps, user):
    if user and user["role"] == "volunteer":
        return rank_opportunities(user, opps)
    for opp in opps:
        opp["score"], opp["reasons"] = None, []
    return opps


# --------------------------------------------------------------------------
# Public pages
# --------------------------------------------------------------------------
@app.route("/health")
def health():
    return {"status": "ok", "app": "VolunteerMatch AI"}


@app.route("/")
def index():
    stats = {
        "opportunities": query("SELECT COUNT(*) n FROM opportunities", one=True)["n"],
        "volunteers": query("SELECT COUNT(*) n FROM users WHERE role='volunteer'", one=True)["n"],
        "ngos": query("SELECT COUNT(*) n FROM users WHERE role='ngo'", one=True)["n"],
        "matches": query("SELECT COUNT(*) n FROM applications WHERE status='accepted'", one=True)["n"],
    }
    featured = with_scores(
        query(OPP_SELECT + " WHERE o.date>=date('now') ORDER BY o.date LIMIT 6"),
        current_user())
    return render_template("index.html", stats=stats, featured=featured)


@app.route("/opportunities")
def opportunities():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    location = request.args.get("location", "").strip()
    sql, args = OPP_SELECT + " WHERE o.date>=date('now')", []
    if q:
        sql += " AND (o.title LIKE ? OR o.description LIKE ? OR o.required_skills LIKE ?)"
        args += [f"%{q}%"] * 3
    if category:
        sql += " AND o.category=?"
        args.append(category)
    if location:
        sql += " AND o.location LIKE ?"
        args.append(f"%{location}%")
    opps = with_scores(query(sql + " ORDER BY o.date", args), current_user())
    return render_template("opportunities.html", opps=opps, q=q,
                           category=category, location=location,
                           heading="Browse Opportunities")


@app.route("/opportunity/<int:opp_id>")
def opportunity_detail(opp_id):
    opp = get_opportunity(opp_id)
    user = current_user()
    score, reasons, application = None, [], None
    if user and user["role"] == "volunteer":
        score, reasons = compatibility(user, opp)
        application = query(
            "SELECT * FROM applications WHERE opportunity_id=? AND volunteer_id=?",
            (opp_id, user["id"]), one=True)
    feedback = query(
        "SELECT f.*, u.name FROM feedback f JOIN users u ON u.id=f.volunteer_id "
        "WHERE f.opportunity_id=? ORDER BY f.created_at DESC", (opp_id,))
    return render_template("opportunity.html", opp=opp, score=score, reasons=reasons,
                           application=application, feedback=feedback)


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        f = request.form
        name, email = f.get("name", "").strip(), f.get("email", "").strip().lower()
        password, role = f.get("password", ""), f.get("role", "volunteer")
        if not name or not email or len(password) < 6 or role not in ("volunteer", "ngo"):
            flash("Fill all fields; password must be at least 6 characters.", "danger")
        elif query("SELECT id FROM users WHERE email=?", (email,), one=True):
            flash("An account with this email already exists. Log in instead.", "warning")
        else:
            uid = execute(
                "INSERT INTO users (name,email,password_hash,role,org_name,location) "
                "VALUES (?,?,?,?,?,?)",
                (name, email, generate_password_hash(password), role,
                 f.get("org_name", "").strip(), f.get("location", "").strip()))
            session["user_id"] = uid
            flash(f"Welcome to VolunteerMatch AI, {name}!", "success")
            return redirect(url_for("profile" if role == "volunteer" else "dashboard"))
    return render_template("auth.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = query("SELECT * FROM users WHERE email=?", (email,), one=True)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['name']}!", "success")
            nxt = request.args.get("next") or ""
            return redirect(nxt if nxt.startswith("/") else url_for("dashboard"))
        flash("Invalid email or password.", "danger")
    return render_template("auth.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------
# Profile & dashboards
# --------------------------------------------------------------------------
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = current_user()
    if request.method == "POST":
        f = request.form
        execute(
            "UPDATE users SET name=?, org_name=?, skills=?, interests=?, "
            "availability_days=?, availability_time=?, experience_years=?, "
            "location=?, preferences=?, bio=? WHERE id=?",
            (f.get("name", user["name"]).strip(), f.get("org_name", "").strip(),
             f.get("skills", "").strip(), f.get("interests", "").strip(),
             ",".join(f.getlist("availability_days")),
             f.get("availability_time", "Any"),
             int(f.get("experience_years") or 0), f.get("location", "").strip(),
             f.get("preferences", "").strip(), f.get("bio", "").strip(), user["id"]))
        flash("Profile updated — your match scores are refreshed!", "success")
        return redirect(url_for("dashboard"))
    return render_template("profile.html", profile=user)


@app.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    if user["role"] == "ngo":
        opps = query(OPP_SELECT + " WHERE o.ngo_id=? ORDER BY o.date", (user["id"],))
        for opp in opps:
            opp["applicants"] = query(
                "SELECT COUNT(*) n FROM applications WHERE opportunity_id=?",
                (opp["id"],), one=True)["n"]
            opp["pending"] = query(
                "SELECT COUNT(*) n FROM applications WHERE opportunity_id=? AND status='pending'",
                (opp["id"],), one=True)["n"]
        feedback = query(
            "SELECT f.*, u.name, o.title FROM feedback f "
            "JOIN users u ON u.id=f.volunteer_id JOIN opportunities o ON o.id=f.opportunity_id "
            "WHERE o.ngo_id=? ORDER BY f.created_at DESC LIMIT 10", (user["id"],))
        return render_template("dashboard_ngo.html", opps=opps, feedback=feedback)

    applied_ids = {r["opportunity_id"] for r in query(
        "SELECT opportunity_id FROM applications WHERE volunteer_id=?", (user["id"],))}
    upcoming = query(OPP_SELECT + " WHERE o.date>=date('now') ORDER BY o.date")
    recommendations = [o for o in rank_opportunities(user, upcoming)
                       if o["id"] not in applied_ids][:4]
    my_apps = query(
        "SELECT a.status, o.* , u.org_name FROM applications a "
        "JOIN opportunities o ON o.id=a.opportunity_id JOIN users u ON u.id=o.ngo_id "
        "WHERE a.volunteer_id=? ORDER BY o.date", (user["id"],))
    return render_template("dashboard_volunteer.html",
                           recommendations=recommendations, my_apps=my_apps)


@app.route("/recommendations")
@role_required("volunteer")
def recommendations():
    user = current_user()
    opps = rank_opportunities(
        user, query(OPP_SELECT + " WHERE o.date>=date('now') ORDER BY o.date"))
    return render_template("opportunities.html", opps=opps, q="", category="",
                           location="", heading="Recommended For You (AI Match)")


@app.route("/my-schedule")
@role_required("volunteer")
def my_schedule():
    user = current_user()
    schedule = query(
        "SELECT a.status, o.*, u.org_name FROM applications a "
        "JOIN opportunities o ON o.id=a.opportunity_id JOIN users u ON u.id=o.ngo_id "
        "WHERE a.volunteer_id=? AND a.status='accepted' AND o.date>=date('now') "
        "ORDER BY o.date", (user["id"],))
    tasks = query(
        "SELECT t.*, o.title AS opp_title FROM tasks t "
        "JOIN opportunities o ON o.id=t.opportunity_id WHERE t.volunteer_id=? "
        "ORDER BY t.done, o.date", (user["id"],))
    history = query(
        "SELECT a.status, o.*, u.org_name, f.rating FROM applications a "
        "JOIN opportunities o ON o.id=a.opportunity_id JOIN users u ON u.id=o.ngo_id "
        "LEFT JOIN feedback f ON f.opportunity_id=o.id AND f.volunteer_id=a.volunteer_id "
        "WHERE a.volunteer_id=? AND (o.date<date('now') OR a.status!='pending') "
        "ORDER BY o.date DESC", (user["id"],))
    return render_template("my.html", schedule=schedule, tasks=tasks, history=history)


# --------------------------------------------------------------------------
# Volunteer actions
# --------------------------------------------------------------------------
@app.route("/apply/<int:opp_id>", methods=["POST"])
@role_required("volunteer")
def apply(opp_id):
    get_opportunity(opp_id)
    try:
        execute("INSERT INTO applications (opportunity_id, volunteer_id) VALUES (?,?)",
                (opp_id, current_user()["id"]))
        flash("Application sent! The NGO will review your match profile.", "success")
    except sqlite3.IntegrityError:
        flash("You have already applied for this opportunity.", "warning")
    return redirect(url_for("opportunity_detail", opp_id=opp_id))


@app.route("/withdraw/<int:opp_id>", methods=["POST"])
@role_required("volunteer")
def withdraw(opp_id):
    execute("DELETE FROM applications WHERE opportunity_id=? AND volunteer_id=?",
            (opp_id, current_user()["id"]))
    execute("DELETE FROM tasks WHERE opportunity_id=? AND volunteer_id=?",
            (opp_id, current_user()["id"]))
    flash("Application withdrawn.", "info")
    return redirect(url_for("dashboard"))


@app.route("/task/<int:task_id>/toggle", methods=["POST"])
@role_required("volunteer")
def toggle_task(task_id):
    execute("UPDATE tasks SET done=1-done WHERE id=? AND volunteer_id=?",
            (task_id, current_user()["id"]))
    return redirect(url_for("my_schedule"))


@app.route("/feedback/<int:opp_id>", methods=["POST"])
@role_required("volunteer")
def give_feedback(opp_id):
    get_opportunity(opp_id)
    rating = int(request.form.get("rating") or 5)
    try:
        execute("INSERT INTO feedback (opportunity_id, volunteer_id, rating, comment) "
                "VALUES (?,?,?,?)",
                (opp_id, current_user()["id"], max(1, min(5, rating)),
                 request.form.get("comment", "").strip()))
        flash("Thanks for your feedback!", "success")
    except sqlite3.IntegrityError:
        flash("You already gave feedback for this opportunity.", "warning")
    return redirect(url_for("opportunity_detail", opp_id=opp_id))


# --------------------------------------------------------------------------
# NGO actions
# --------------------------------------------------------------------------
def _opp_form_values():
    f = request.form
    return (f.get("title", "").strip(), f.get("description", "").strip(),
            f.get("category", "Community"), f.get("required_skills", "").strip(),
            f.get("date", ""), f.get("time", "").strip(),
            f.get("location", "").strip(), int(f.get("volunteers_needed") or 10))


@app.route("/ngo/opportunity/new", methods=["GET", "POST"])
@role_required("ngo")
def new_opportunity():
    if request.method == "POST":
        vals = _opp_form_values()
        if not vals[0] or not vals[1] or not vals[4]:
            flash("Title, description and date are required.", "danger")
        else:
            execute("INSERT INTO opportunities (ngo_id,title,description,category,"
                    "required_skills,date,time,location,volunteers_needed) "
                    "VALUES (?,?,?,?,?,?,?,?,?)", (current_user()["id"], *vals))
            flash("Opportunity published! Volunteers can now discover it.", "success")
            return redirect(url_for("dashboard"))
    return render_template("opportunity_form.html", opp=None)


@app.route("/ngo/opportunity/<int:opp_id>/edit", methods=["GET", "POST"])
@role_required("ngo")
def edit_opportunity(opp_id):
    opp = get_opportunity(opp_id)
    if opp["ngo_id"] != current_user()["id"]:
        abort(403)
    if request.method == "POST":
        execute("UPDATE opportunities SET title=?,description=?,category=?,"
                "required_skills=?,date=?,time=?,location=?,volunteers_needed=? "
                "WHERE id=?", (*_opp_form_values(), opp_id))
        flash("Opportunity updated.", "success")
        return redirect(url_for("dashboard"))
    return render_template("opportunity_form.html", opp=opp)


@app.route("/ngo/opportunity/<int:opp_id>/delete", methods=["POST"])
@role_required("ngo")
def delete_opportunity(opp_id):
    opp = get_opportunity(opp_id)
    if opp["ngo_id"] != current_user()["id"]:
        abort(403)
    execute("DELETE FROM opportunities WHERE id=?", (opp_id,))
    flash("Opportunity deleted.", "info")
    return redirect(url_for("dashboard"))


@app.route("/ngo/opportunity/<int:opp_id>/applicants")
@role_required("ngo")
def applicants(opp_id):
    opp = get_opportunity(opp_id)
    if opp["ngo_id"] != current_user()["id"]:
        abort(403)
    rows = query(
        "SELECT a.id AS application_id, a.status, u.* FROM applications a "
        "JOIN users u ON u.id=a.volunteer_id WHERE a.opportunity_id=? "
        "ORDER BY a.applied_at", (opp_id,))
    for row in rows:
        row["score"], row["reasons"] = compatibility(row, opp)
    rows.sort(key=lambda r: r["score"], reverse=True)
    return render_template("applicants.html", opp=opp, applicants=rows)


@app.route("/ngo/application/<int:app_id>/<action>", methods=["POST"])
@role_required("ngo")
def decide_application(app_id, action):
    if action not in ("accept", "reject"):
        abort(404)
    row = query("SELECT a.*, o.ngo_id, o.title FROM applications a "
                "JOIN opportunities o ON o.id=a.opportunity_id WHERE a.id=?",
                (app_id,), one=True)
    if not row or row["ngo_id"] != current_user()["id"]:
        abort(403)
    status = "accepted" if action == "accept" else "rejected"
    execute("UPDATE applications SET status=? WHERE id=?", (status, app_id))
    if status == "accepted":
        for title in ("Confirm your attendance", "Reach the venue 15 minutes early",
                      "Carry a water bottle and ID card"):
            execute("INSERT INTO tasks (opportunity_id, volunteer_id, title) VALUES (?,?,?)",
                    (row["opportunity_id"], row["volunteer_id"], title))
    flash(f"Volunteer {status}.", "success")
    return redirect(url_for("applicants", opp_id=row["opportunity_id"]))


@app.route("/ngo/opportunity/<int:opp_id>/task", methods=["POST"])
@role_required("ngo")
def assign_task(opp_id):
    opp = get_opportunity(opp_id)
    if opp["ngo_id"] != current_user()["id"]:
        abort(403)
    volunteer_id = int(request.form.get("volunteer_id") or 0)
    title = request.form.get("title", "").strip()
    if volunteer_id and title:
        execute("INSERT INTO tasks (opportunity_id, volunteer_id, title) VALUES (?,?,?)",
                (opp_id, volunteer_id, title))
        flash("Task assigned.", "success")
    return redirect(url_for("applicants", opp_id=opp_id))


@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403,
                           message="You do not have access to this page."), 403


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404,
                           message="This page does not exist."), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
