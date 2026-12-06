import io
import re
import sqlite3

import pytest
from PIL import Image
from sqlalchemy.exc import IntegrityError

import ml
from app import make_qr_png
from conftest import token
from insights import classes_needed, rule_risk, student_insights
from models import Attendance, Student, db


def scan(client, session_id, student_id):
    return client.post(
        "/api/scan",
        json={"session_id": session_id, "student_id": student_id},
        headers={"X-CSRF-Token": token(client)},
    )


def test_login_required_and_wrong_password(client, login):
    assert client.get("/admin").status_code == 302
    assert login("admin", "wrong").status_code == 401
    assert login("nobody", "password1").status_code == 401
    assert login("admin").status_code == 302


def test_passwords_are_hashed(app):
    from models import User

    with app.app_context():
        assert all(u.password_hash != "password1" and u.password_hash for u in User.query.all())


def test_role_permissions(client, login):
    login("s1")
    assert client.get("/admin").status_code == 403
    assert client.get("/faculty").status_code == 403
    assert scan(client, 1, "S1").status_code == 403
    assert client.get("/student").status_code == 200
    assert client.get("/student/S1").status_code == 200
    assert client.get("/student/S2").status_code == 403


def test_faculty_cannot_use_admin_or_student_pages(client, login):
    login("fac1")
    assert client.get("/admin").status_code == 403
    assert client.get("/student/S1").status_code == 403
    assert client.get("/faculty").status_code == 200


def test_admin_can_view_any_student(client, login):
    login("admin")
    assert client.get("/admin").status_code == 200
    assert client.get("/student/S2").status_code == 200


def test_csrf_blocks_posts_without_token(client, login):
    login("fac1")
    assert client.post("/api/scan", json={"session_id": 1, "student_id": "S1"}).status_code == 400
    assert client.post("/logout").status_code == 400
    assert client.post("/faculty/sessions", data={"subject": "X", "class_key": "BSC||A"}).status_code == 400


def test_student_qr_generation(client, login):
    login("s1")
    html = client.get("/student").get_data(as_text=True)
    match = re.search(r'src="data:image/png;base64,([^"]+)"', html)
    assert match
    png = make_qr_png("S1")
    image = Image.open(io.BytesIO(png)).convert("RGB")
    assert image.format == "PNG" or png[:4] == b"\x89PNG"
    assert image.getpixel((0, 0)) == (255, 255, 255)
    colors = {c for _, c in image.getcolors(maxcolors=10)}
    assert (0, 0, 0) in colors and (255, 255, 255) in colors


def test_open_and_close_session_flow(client, login, app):
    login("fac1")
    t = token(client)
    r = client.post("/faculty/sessions", data={"subject": "Maths", "class_key": "BSC||A", "csrf_token": t})
    assert r.status_code == 302
    clash = client.post("/faculty/sessions", data={"subject": "Maths", "class_key": "BSC||A", "csrf_token": t})
    assert clash.status_code == 302
    page = client.get("/faculty").get_data(as_text=True)
    assert "already has an open lecture" in page
    bad = client.post("/faculty/sessions", data={"subject": "", "class_key": "BSC||A", "csrf_token": t})
    assert bad.status_code == 302
    assert "Enter a subject" in client.get("/faculty").get_data(as_text=True)
    sid = int(r.headers["Location"].rsplit("/", 1)[1])
    assert client.post(f"/faculty/session/{sid}/close", data={"csrf_token": t}).status_code == 302
    assert scan(client, sid, "S1").status_code == 409


def test_scan_saves_and_blocks_duplicates(client, login, make_session, app):
    sid = make_session(status="open")
    login("fac1")
    ok = scan(client, sid, "S1")
    assert ok.status_code == 200 and ok.get_json()["present_count"] == 1
    dup = scan(client, sid, "S1")
    assert dup.status_code == 409 and dup.get_json()["code"] == "duplicate"
    with app.app_context():
        assert Attendance.query.filter_by(session_id=sid, student_id="S1").count() == 1


def test_scan_validation_errors(client, login, make_session):
    sid = make_session(status="open")
    login("fac1")
    assert scan(client, sid, "NOPE").get_json()["code"] == "invalid_qr"
    assert scan(client, sid, "bad id!").get_json()["code"] == "invalid_qr"
    assert scan(client, sid, "S3").get_json()["code"] == "wrong_class"
    assert scan(client, 9999, "S1").status_code == 404
    other = make_session(subject="Physics", status="open", owner="fac2")
    assert scan(client, other, "S1").status_code == 403


def test_database_enforces_one_record_per_student_per_session(app, make_session):
    sid = make_session(status="open", present=["S1"])
    with app.app_context():
        db.session.add(Attendance(student_id="S1", session_id=sid, status="Present"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_one_open_session_per_subject_and_class_at_db_level(app, make_session):
    make_session(status="open")
    with pytest.raises(IntegrityError):
        make_session(status="open")


def test_percentages_and_zero_denominator(app, make_session, client, login):
    with app.app_context():
        student = db.session.get(Student, "S1")
        empty = student_insights(student, "T1")
        assert empty.overall.percent is None and empty.overall.needed is None
    login("s1")
    assert "No completed lectures" in client.get("/student").get_data(as_text=True)
    make_session(present=["S1", "S2"])
    make_session(present=["S1"])
    make_session(present=[])
    make_session(subject="Physics", present=["S1"])
    make_session(division="B", present=["S3"])
    make_session(status="open", present=["S1"])
    make_session(term="OLD", present=[])
    with app.app_context():
        data = student_insights(db.session.get(Student, "S1"), "T1")
        by = {s.subject: s for s in data.subjects}
        assert (by["Maths"].attended, by["Maths"].total, by["Maths"].percent) == (2, 3, 66.7)
        assert (by["Physics"].attended, by["Physics"].total, by["Physics"].percent) == (1, 1, 100.0)
        assert (data.overall.attended, data.overall.total) == (3, 4)
        s2 = student_insights(db.session.get(Student, "S2"), "T1")
        assert s2.overall.total == 4 and s2.overall.attended == 1
    page = client.get("/student").get_data(as_text=True)
    assert "75.0%" in page and "Maths" in page


def test_legacy_records_are_historical_and_not_counted(app, make_session, client, login):
    make_session(present=["S1"])
    with app.app_context():
        for _ in range(3):
            db.session.add(Attendance(student_id="S1", subject="Maths", status="Present", date="2025-01-01"))
        db.session.commit()
        data = student_insights(db.session.get(Student, "S1"), "T1")
        assert (data.overall.attended, data.overall.total) == (1, 1)
    login("s1")
    page = client.get("/student").get_data(as_text=True)
    assert "Historical entries" in page and "not counted in percentages" in page


def test_classes_needed_math():
    assert classes_needed(4, 8) == 8
    assert classes_needed(6, 8) == 0
    assert classes_needed(0, 4) == 12
    assert classes_needed(3, 4) == 0
    for attended, total in [(1, 5), (7, 11), (2, 9), (13, 20)]:
        n = classes_needed(attended, total)
        assert 100 * (attended + n) >= 75 * (total + n)
        if n:
            assert 100 * (attended + n - 1) < 75 * (total + n - 1)


def test_rule_based_risk_reasons():
    flags = [True, True, True, True, False, False, True, False, False, True]
    risk = rule_risk(len(flags), sum(flags), flags)
    assert risk["level"] == "high"
    assert "Attended 2 of the last 5 lectures." in risk["reasons"]
    assert rule_risk(0, 0, [])["reasons"] == ["No completed lectures"]
    steady = [True] * 8
    assert rule_risk(8, 8, steady)["level"] == "low"
    assert rule_risk(2, 1, [True, False])["level"] == "none"


def test_admin_student_crud_and_validation(client, login, app):
    login("admin")
    t = token(client)
    form = {"name": "Dev", "roll_no": "S9", "course": "BSC", "division": "a", "year": "2", "password": "longenough", "csrf_token": t}
    assert client.post("/admin/students", data=form).status_code == 302
    with app.app_context():
        student = db.session.get(Student, "S9")
        assert student.division == "A" and student.user.role == "student"
    client.post("/admin/students", data=form)
    assert "already exists" in client.get("/admin").get_data(as_text=True)
    bad = dict(form, roll_no="x y", password="short")
    client.post("/admin/students", data=bad)
    page = client.get("/admin").get_data(as_text=True)
    assert "Roll number must be" in page and "Password must be" in page
    assert client.post("/admin/students/S9/delete", data={"csrf_token": t}).status_code == 302
    with app.app_context():
        assert db.session.get(Student, "S9") is None


def test_production_requires_secret_and_disables_debug(monkeypatch, tmp_path):
    from app import create_app

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError):
        create_app()
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'p.db'}")
    app = create_app()
    assert app.debug is False and app.config["SESSION_COOKIE_SECURE"] is True
    client = app.test_client()
    assert client.get("/login").status_code == 301
    secure = client.get("/login", headers={"X-Forwarded-Proto": "https"})
    assert secure.status_code == 200 and "Strict-Transport-Security" in secure.headers


def test_postgres_url_is_normalized():
    from config import normalize_database_url

    assert normalize_database_url("postgres://u:p@h/db") == "postgresql+psycopg2://u:p@h/db"
    assert normalize_database_url("postgresql://u:p@h/db") == "postgresql+psycopg2://u:p@h/db"
    assert normalize_database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_legacy_database_upgrade_preserves_rows(tmp_path):
    from app import create_app
    from schema import upgrade_schema

    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE student (id VARCHAR(20) PRIMARY KEY, name VARCHAR(100) NOT NULL, roll_no VARCHAR(50), course VARCHAR(100), year VARCHAR(10), division VARCHAR(5));
        CREATE TABLE attendance (id INTEGER PRIMARY KEY, student_id VARCHAR(20), status VARCHAR(10), date VARCHAR(20), FOREIGN KEY(student_id) REFERENCES student (id));
        INSERT INTO student VALUES ('L1','Legacy One','L1','BSC','2','A');
        INSERT INTO attendance VALUES (1,'L1','Present','2026-01-18 17:02'),(2,'L1','Present','2026-01-18 17:02');
        """
    )
    conn.commit()
    conn.close()
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}", "AUTO_CREATE_DB": False, "TESTING": True})
    with app.app_context():
        first = upgrade_schema(db.engine)
        assert any("session_id" in a for a in first) and any("unique index" in a for a in first)
        assert upgrade_schema(db.engine) == []
        rows = Attendance.query.order_by(Attendance.id).all()
        assert len(rows) == 2 and all(r.session_id is None for r in rows)
        assert rows[0].date == "2026-01-18 17:02"
        data = student_insights(db.session.get(Student, "L1"), "T1")
        assert data.overall.total == 0
        db.session.add(Attendance(student_id="L1", session_id=None, status="Present"))
        db.session.add(Attendance(student_id="L1", session_id=None, status="Present"))
        db.session.commit()


def test_ml_refuses_unsuitable_real_data():
    ok, reason = ml.check_suitability([{"term": "A", "features": [1, 1, 0, 5], "label": 0}] * 10)
    assert not ok and "terms" in reason


def test_ml_synthetic_training_holds_out_terms(tmp_path):
    pytest.importorskip("sklearn")
    examples = ml.synthetic_examples()
    ok, _ = ml.check_suitability(examples)
    assert ok
    model, meta = ml.train_and_evaluate(examples, "synthetic")
    assert meta["synthetic"] is True
    assert not set(meta["train_terms"]) & set(meta["test_terms"])
    assert meta["metrics"]["roc_auc"] > 0.6
    path = tmp_path / "m.joblib"
    ml.save_bundle(model, meta, path)
    bundle = ml.load_bundle(path)
    assert 0 <= ml.predict_risk(bundle, [True, False, False, True, False, False]) <= 1
    assert ml.predict_risk(bundle, [True, True]) is None
    assert ml.predict_risk(None, [True] * 6) is None


def test_demo_seed_is_idempotent_and_fictional(app):
    from seed import seed_demo

    with app.app_context():
        first = seed_demo("demo1234", "T1")
        second = seed_demo("demo1234", "T1")
        assert first["students"] == 12 and first["sessions"] == 30
        assert second == {"users": 0, "students": 0, "sessions": 0, "attendance": 0}
        data = student_insights(db.session.get(Student, "DEMO002"), "T1")
        for subject in data.subjects:
            assert subject.last_attended == 2
            assert subject.risk["level"] == "high"
            assert "Attended 2 of the last 5 lectures." in subject.risk["reasons"]
        empty_class = student_insights(db.session.get(Student, "DEMO011"), "T1")
        assert empty_class.overall.total == 0
