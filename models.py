from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Index, UniqueConstraint, text

db = SQLAlchemy()


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Student(db.Model):
    __tablename__ = "student"

    id = db.Column(db.String(20), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    roll_no = db.Column(db.String(50))
    course = db.Column(db.String(100))
    year = db.Column(db.String(10))
    division = db.Column(db.String(5))

    @property
    def class_label(self):
        return f"{self.course or '-'} / Div {self.division or '-'}"


class User(db.Model):
    __tablename__ = "app_user"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False)
    display_name = db.Column(db.String(100), nullable=False)
    student_id = db.Column(db.String(20), db.ForeignKey("student.id"), unique=True)

    student = db.relationship("Student", backref=db.backref("user", uselist=False))


class LectureSession(db.Model):
    __tablename__ = "lecture_session"
    __table_args__ = (
        Index(
            "uq_one_open_session",
            "subject",
            "course",
            "division",
            unique=True,
            sqlite_where=text("status = 'open'"),
            postgresql_where=text("status = 'open'"),
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    subject = db.Column(db.String(80), nullable=False)
    course = db.Column(db.String(100))
    division = db.Column(db.String(5))
    term = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="open")
    opened_by = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=False)
    opened_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    closed_at = db.Column(db.DateTime)

    opener = db.relationship("User")

    @property
    def class_label(self):
        return f"{self.course or '-'} / Div {self.division or '-'}"


class Attendance(db.Model):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("session_id", "student_id", name="uq_attendance_session_student"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.String(20), db.ForeignKey("student.id"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("lecture_session.id"))
    subject = db.Column(db.String(50))
    status = db.Column(db.String(10), default="Present")
    date = db.Column(db.String(20))
    time = db.Column(db.String(20))
    marked_at = db.Column(db.DateTime, default=utcnow)

    student = db.relationship("Student", backref="attendance_records")
    session = db.relationship("LectureSession", backref="records")
