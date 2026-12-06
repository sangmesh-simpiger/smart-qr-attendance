import base64
from datetime import datetime
import hmac
import io
import re
import secrets
from functools import wraps
from zoneinfo import ZoneInfo

import qrcode
from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from qrcode.constants import ERROR_CORRECT_M
from sqlalchemy import event, func
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import ml
from cli import register_commands
from config import build_config
from insights import student_insights
from models import Attendance, LectureSession, Student, User, db, utcnow

ROLE_HOME = {"admin": "admin_dashboard", "faculty": "faculty_portal", "student": "student_profile"}
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
DUMMY_HASH = generate_password_hash("not-a-real-password")


@event.listens_for(Engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection, _record):
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def make_qr_png(data):
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=10, border=4)
    qr.add_data(str(data))
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def wants_json():
    return request.path.startswith("/api/")


def api_error(code, message, status):
    return jsonify(ok=False, code=code, message=message), status


def csrf_token():
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            if wants_json():
                return api_error("auth_required", "Please sign in again.", 401)
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(*args, **kwargs):
            if g.user.role not in roles:
                if wants_json():
                    return api_error("forbidden", "You do not have permission to do that.", 403)
                abort(403)
            return view(*args, **kwargs)

        return wrapper

    return decorator


def form_error(message, endpoint, **values):
    flash(message, "error")
    return redirect(url_for(endpoint, **values))


def class_options():
    rows = (
        db.session.query(Student.course, Student.division)
        .filter(Student.course.isnot(None), Student.division.isnot(None))
        .distinct()
        .order_by(Student.course, Student.division)
        .all()
    )
    return [(c, d) for c, d in rows]


def validate_student_form(form, require_password):
    errors = []
    name = (form.get("name") or "").strip()
    roll_no = (form.get("roll_no") or "").strip()
    course = (form.get("course") or "").strip()
    division = (form.get("division") or "").strip().upper()
    year = (form.get("year") or "").strip()
    password = form.get("password") or ""
    if not name or len(name) > 100:
        errors.append("Name is required (max 100 characters).")
    if not ID_PATTERN.match(roll_no):
        errors.append("Roll number must be 1-20 letters, digits, dashes or underscores.")
    if not course or len(course) > 100:
        errors.append("Course is required (max 100 characters).")
    if not division or len(division) > 5:
        errors.append("Division is required (max 5 characters).")
    if year not in {"1", "2", "3", "4"}:
        errors.append("Year must be 1, 2, 3 or 4.")
    if (require_password or password) and len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    return errors, {"name": name, "roll_no": roll_no, "course": course, "division": division, "year": year, "password": password}


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(build_config())
    if test_config:
        app.config.update(test_config)
    if app.config["PRODUCTION"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    register_commands(app)
    with app.app_context():
        if app.config["AUTO_CREATE_DB"]:
            db.create_all()
    app.extensions["risk_model"] = ml.load_bundle(app.config["MODEL_PATH"])

    @app.template_global()
    def csrf():
        return csrf_token()

    @app.template_filter("localtime")
    def localtime(value):
        if value is None:
            return "-"
        from datetime import timezone

        zone = ZoneInfo(app.config["DISPLAY_TZ"])
        return value.replace(tzinfo=timezone.utc).astimezone(zone).strftime("%d %b %Y, %I:%M %p")

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid:
            g.user = db.session.get(User, uid)
            if g.user is None:
                session.pop("uid", None)

    @app.before_request
    def enforce_https():
        if app.config["PRODUCTION"] and not request.is_secure and request.path != "/healthz":
            return redirect(request.url.replace("http://", "https://", 1), code=301)

    @app.before_request
    def protect_csrf():
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return None
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token") or ""
        expected = session.get("_csrf") or ""
        if not expected or not hmac.compare_digest(sent, expected):
            if wants_json():
                return api_error("csrf", "Security token missing or expired. Reload the page and try again.", 400)
            return render_template("error.html", code=400, message="Your form expired. Go back, reload the page and try again."), 400
        return None

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if app.config["PRODUCTION"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if g.get("user") is not None:
            response.headers["Cache-Control"] = "no-store"
        return response

    def render_error(code, message):
        if wants_json():
            return api_error("error", message, code)
        return render_template("error.html", code=code, message=message), code

    @app.errorhandler(403)
    def forbidden(_e):
        return render_error(403, "You do not have access to this page.")

    @app.errorhandler(404)
    def not_found(_e):
        return render_error(404, "That page or record was not found.")

    @app.errorhandler(500)
    def server_error(_e):
        db.session.rollback()
        return render_error(500, "Something went wrong on our side.")

    @app.route("/healthz")
    def healthz():
        return "ok"

    @app.route("/")
    def index():
        if g.user:
            return redirect(url_for(ROLE_HOME[g.user.role]))
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            if g.user:
                return redirect(url_for(ROLE_HOME[g.user.role]))
            return render_template("login.html")
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter_by(username=username).first() if username else None
        valid = check_password_hash(user.password_hash if user else DUMMY_HASH, password)
        if not user or not valid:
            flash("Incorrect username or password.", "error")
            return render_template("login.html", username=username), 401
        session.clear()
        session["uid"] = user.id
        session.permanent = True
        return redirect(url_for(ROLE_HOME[user.role]))

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/admin")
    @role_required("admin")
    def admin_dashboard():
        students = Student.query.order_by(Student.id).all()
        sessions = LectureSession.query.order_by(LectureSession.opened_at.desc()).limit(20).all()
        counts = dict(
            db.session.query(Attendance.session_id, func.count(Attendance.id))
            .filter(Attendance.session_id.isnot(None))
            .group_by(Attendance.session_id)
            .all()
        )
        legacy = Attendance.query.filter(Attendance.session_id.is_(None)).order_by(Attendance.id.desc()).all()
        stats = {
            "students": len(students),
            "completed": LectureSession.query.filter_by(status="closed").count(),
            "open": LectureSession.query.filter_by(status="open").count(),
            "historical": len(legacy),
        }
        return render_template(
            "admin.html", students=students, sessions=sessions, counts=counts, legacy=legacy, stats=stats
        )

    @app.route("/admin/students", methods=["POST"])
    @role_required("admin")
    def add_student():
        errors, data = validate_student_form(request.form, require_password=True)
        if errors:
            return form_error(" ".join(errors), "admin_dashboard")
        if db.session.get(Student, data["roll_no"]) or User.query.filter_by(username=data["roll_no"].lower()).first():
            return form_error(f"A student with roll number {data['roll_no']} already exists.", "admin_dashboard")
        student = Student(
            id=data["roll_no"], name=data["name"], roll_no=data["roll_no"], course=data["course"],
            year=data["year"], division=data["division"],
        )
        db.session.add(student)
        db.session.flush()
        db.session.add(
            User(
                username=data["roll_no"].lower(), role="student", display_name=data["name"],
                password_hash=generate_password_hash(data["password"]), student_id=student.id,
            )
        )
        db.session.commit()
        flash(f"Added {student.name}.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/students/<sid>/edit", methods=["GET", "POST"])
    @role_required("admin")
    def edit_student(sid):
        student = db.session.get(Student, sid) or abort(404)
        if request.method == "GET":
            return render_template("edit_student.html", student=student)
        errors, data = validate_student_form(request.form, require_password=False)
        if errors:
            return form_error(" ".join(errors), "edit_student", sid=sid)
        student.name, student.roll_no, student.course = data["name"], data["roll_no"], data["course"]
        student.year, student.division = data["year"], data["division"]
        user = student.user
        if user:
            user.display_name = student.name
        if data["password"]:
            if user is None:
                user = User(username=student.id.lower(), role="student", display_name=student.name,
                            password_hash="", student_id=student.id)
                db.session.add(user)
            user.password_hash = generate_password_hash(data["password"])
        db.session.commit()
        flash("Student updated.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/students/<sid>/delete", methods=["POST"])
    @role_required("admin")
    def delete_student(sid):
        student = db.session.get(Student, sid) or abort(404)
        Attendance.query.filter_by(student_id=sid).delete()
        User.query.filter_by(student_id=sid).delete()
        db.session.delete(student)
        db.session.commit()
        flash(f"Deleted {student.name} and their attendance records.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/faculty")
    @role_required("faculty", "admin")
    def faculty_portal():
        query = LectureSession.query
        if g.user.role == "faculty":
            query = query.filter_by(opened_by=g.user.id)
        open_sessions = query.filter_by(status="open").order_by(LectureSession.opened_at.desc()).all()
        recent = query.filter_by(status="closed").order_by(LectureSession.closed_at.desc()).limit(10).all()
        subjects = [row[0] for row in db.session.query(LectureSession.subject).distinct().order_by(LectureSession.subject)]
        counts = dict(
            db.session.query(Attendance.session_id, func.count(Attendance.id))
            .filter(Attendance.session_id.isnot(None))
            .group_by(Attendance.session_id)
            .all()
        )
        return render_template(
            "faculty.html", open_sessions=open_sessions, recent=recent, classes=class_options(),
            subjects=subjects, counts=counts,
        )

    @app.route("/faculty/sessions", methods=["POST"])
    @role_required("faculty", "admin")
    def open_session():
        subject = " ".join((request.form.get("subject") or "").split())
        class_key = request.form.get("class_key") or ""
        course, _, division = class_key.partition("||")
        if not subject or len(subject) > 80:
            return form_error("Enter a subject (max 80 characters).", "faculty_portal")
        if (course, division) not in class_options():
            return form_error("Choose a class from the list.", "faculty_portal")
        clash = LectureSession.query.filter_by(subject=subject, course=course, division=division, status="open").first()
        if clash:
            return form_error("That subject and class already has an open lecture. Close it first.", "faculty_portal")
        lecture = LectureSession(
            subject=subject, course=course, division=division, term=app.config["CURRENT_TERM"],
            status="open", opened_by=g.user.id,
        )
        db.session.add(lecture)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return form_error("That subject and class already has an open lecture. Close it first.", "faculty_portal")
        return redirect(url_for("lecture_page", session_id=lecture.id))

    def owned_session_or_abort(session_id):
        lecture = db.session.get(LectureSession, session_id) or abort(404)
        if g.user.role != "admin" and lecture.opened_by != g.user.id:
            abort(403)
        return lecture

    @app.route("/faculty/session/<int:session_id>")
    @role_required("faculty", "admin")
    def lecture_page(session_id):
        lecture = owned_session_or_abort(session_id)
        roster = Student.query.filter_by(course=lecture.course, division=lecture.division).order_by(Student.id).all()
        marks = {
            r.student_id: r
            for r in Attendance.query.filter_by(session_id=lecture.id).order_by(Attendance.marked_at).all()
        }
        return render_template("session.html", lecture=lecture, roster=roster, marks=marks)

    @app.route("/faculty/session/<int:session_id>/close", methods=["POST"])
    @role_required("faculty", "admin")
    def close_session(session_id):
        lecture = owned_session_or_abort(session_id)
        if lecture.status == "open":
            lecture.status = "closed"
            lecture.closed_at = utcnow()
            db.session.commit()
            flash("Lecture closed. It now counts toward attendance percentages.", "success")
        return redirect(url_for("lecture_page", session_id=lecture.id))

    @app.route("/api/scan", methods=["POST"])
    @role_required("faculty", "admin")
    def api_scan():
        payload = request.get_json(silent=True) or request.form
        try:
            session_id = int(payload.get("session_id"))
        except (TypeError, ValueError):
            return api_error("bad_request", "Missing or invalid lecture session.", 400)
        raw = payload.get("student_id")
        student_id = raw.strip() if isinstance(raw, str) else ""
        lecture = db.session.get(LectureSession, session_id)
        if lecture is None:
            return api_error("session_not_found", "Lecture session not found.", 404)
        if g.user.role != "admin" and lecture.opened_by != g.user.id:
            return api_error("forbidden", "This lecture belongs to another faculty member.", 403)
        if lecture.status != "open":
            return api_error("session_closed", "This lecture is closed. Open a new one to continue.", 409)
        student = db.session.get(Student, student_id) if ID_PATTERN.match(student_id) else None
        if student is None:
            return api_error("invalid_qr", "This QR code is not a valid student code.", 404)
        if (student.course, student.division) != (lecture.course, lecture.division):
            return api_error("wrong_class", f"{student.name} is not in {lecture.class_label}.", 422)
        already = Attendance.query.filter_by(session_id=lecture.id, student_id=student.id).first()
        if already:
            return api_error("duplicate", f"{student.name} is already marked present for this lecture.", 409)
        now = utcnow()
        local_now = datetime.now(ZoneInfo(app.config["DISPLAY_TZ"]))
        db.session.add(
            Attendance(
                student_id=student.id, session_id=lecture.id, subject=lecture.subject, status="Present",
                date=local_now.strftime("%Y-%m-%d"), time=local_now.strftime("%I:%M %p"), marked_at=now,
            )
        )
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return api_error("duplicate", f"{student.name} is already marked present for this lecture.", 409)
        present = Attendance.query.filter_by(session_id=lecture.id).count()
        return jsonify(
            ok=True, code="marked", message=f"{student.name} marked present.",
            student={"id": student.id, "name": student.name, "roll_no": student.roll_no},
            present_count=present,
        )

    @app.route("/student")
    @app.route("/student/<sid>")
    @login_required
    def student_profile(sid=None):
        if g.user.role == "student":
            if sid and sid != g.user.student_id:
                abort(403)
            sid = g.user.student_id
        elif g.user.role == "admin":
            if not sid:
                return redirect(url_for("admin_dashboard"))
        else:
            abort(403)
        student = db.session.get(Student, sid) if sid else None
        if student is None:
            abort(404)
        data = student_insights(student, app.config["CURRENT_TERM"])
        bundle = app.extensions["risk_model"]
        forecasts = {}
        for stats in data.subjects:
            probability = ml.predict_risk(bundle, stats.flags)
            if probability is not None:
                forecasts[stats.subject] = round(probability * 100)
        historical = (
            Attendance.query.filter_by(student_id=student.id).filter(Attendance.session_id.is_(None))
            .order_by(Attendance.id.desc()).all()
        )
        qr_base64 = base64.b64encode(make_qr_png(student.id)).decode("ascii")
        return render_template(
            "student.html", student=student, qr_code=qr_base64, data=data, forecasts=forecasts,
            model_meta=bundle["meta"] if bundle else None, historical=historical,
            term=app.config["CURRENT_TERM"], target=app.config["ATTENDANCE_TARGET"],
        )

    return app
