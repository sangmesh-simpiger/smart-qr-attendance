import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from models import Attendance, LectureSession, Student, User, db, utcnow


@pytest.fixture()
def app(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}",
            "SECRET_KEY": "test-secret",
            "CURRENT_TERM": "T1",
            "MODEL_PATH": str(tmp_path / "none.joblib"),
        }
    )
    with app.app_context():
        db.create_all()
        students = [
            Student(id="S1", name="Asha", roll_no="S1", course="BSC", year="2", division="A"),
            Student(id="S2", name="Bala", roll_no="S2", course="BSC", year="2", division="A"),
            Student(id="S3", name="Chitra", roll_no="S3", course="BSC", year="2", division="B"),
        ]
        db.session.add_all(students)
        db.session.flush()
        for username, role, student_id in [
            ("admin", "admin", None), ("fac1", "faculty", None), ("fac2", "faculty", None),
            ("s1", "student", "S1"), ("s2", "student", "S2"),
        ]:
            db.session.add(
                User(username=username, role=role, display_name=username.title(),
                     password_hash=generate_password_hash("password1"), student_id=student_id)
            )
        db.session.commit()
    return app


@pytest.fixture()
def client(app):
    return app.test_client()


def token(client):
    client.get("/", follow_redirects=True)
    with client.session_transaction() as sess:
        return sess["_csrf"]


@pytest.fixture()
def login(client):
    def do(username, password="password1"):
        t = token(client)
        return client.post("/login", data={"username": username, "password": password, "csrf_token": t})

    return do


@pytest.fixture()
def make_session(app):
    def create(subject="Maths", division="A", status="closed", owner="fac1", term="T1", present=()):
        with app.app_context():
            owner_id = User.query.filter_by(username=owner).one().id
            lecture = LectureSession(
                subject=subject, course="BSC", division=division, term=term, status=status,
                opened_by=owner_id, closed_at=utcnow() if status == "closed" else None,
            )
            db.session.add(lecture)
            db.session.flush()
            for sid in present:
                db.session.add(Attendance(student_id=sid, session_id=lecture.id, subject=subject, status="Present"))
            db.session.commit()
            return lecture.id

    return create
