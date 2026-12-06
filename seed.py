import random
from datetime import timedelta

from werkzeug.security import generate_password_hash

from models import Attendance, LectureSession, Student, User, db, utcnow

DEMO_COURSE = "B.Sc. IT"
DEMO_STUDENTS = [
    ("DEMO001", "Aarav Kapoor", "A"),
    ("DEMO002", "Diya Nair", "A"),
    ("DEMO003", "Kabir Menon", "A"),
    ("DEMO004", "Meera Joshi", "A"),
    ("DEMO005", "Rohan Desai", "A"),
    ("DEMO006", "Isha Pillai", "A"),
    ("DEMO007", "Yash Bhatt", "A"),
    ("DEMO008", "Tara Rao", "A"),
    ("DEMO009", "Vivaan Shah", "A"),
    ("DEMO010", "Anaya Iyer", "A"),
    ("DEMO011", "Neel Chopra", "B"),
    ("DEMO012", "Sara Dsouza", "B"),
]
DEMO_SUBJECTS = [
    ("Database Systems", "demo.mehta"),
    ("Python Programming", "demo.iyer"),
    ("Computer Networks", "demo.mehta"),
]
LECTURES_PER_SUBJECT = 10
FIXED_PATTERNS = {
    "DEMO001": [1, 1, 1, 1, 1, 1, 0, 1, 1, 1],
    "DEMO002": [1, 1, 1, 1, 1, 0, 1, 0, 0, 1],
    "DEMO003": [0, 0, 1, 0, 1, 1, 1, 1, 1, 1],
}


def add_user(username, role, display_name, password, student_id=None):
    user = User.query.filter_by(username=username).first()
    if user:
        return user, False
    user = User(
        username=username,
        role=role,
        display_name=display_name,
        password_hash=generate_password_hash(password),
        student_id=student_id,
    )
    db.session.add(user)
    return user, True


def seed_demo(password, term):
    created = {"users": 0, "students": 0, "sessions": 0, "attendance": 0}
    rng = random.Random(42)

    for username, role, name in [
        ("demo.admin", "admin", "Demo Admin"),
        ("demo.mehta", "faculty", "Prof. Mehta (demo)"),
        ("demo.iyer", "faculty", "Prof. Iyer (demo)"),
    ]:
        created["users"] += add_user(username, role, name, password)[1]

    students = {}
    for student_id, name, division in DEMO_STUDENTS:
        student = db.session.get(Student, student_id)
        if student is None:
            student = Student(
                id=student_id, name=name, roll_no=student_id, course=DEMO_COURSE, year="2", division=division
            )
            db.session.add(student)
            created["students"] += 1
        students[student_id] = student
        created["users"] += add_user(student_id.lower(), "student", name, password, student_id)[1]
    db.session.flush()

    faculty = {u.username: u for u in User.query.filter_by(role="faculty")}
    base = utcnow() - timedelta(days=42)
    class_a = [sid for sid, _, div in DEMO_STUDENTS if div == "A"]
    random_profiles = {sid: rng.uniform(0.6, 0.95) for sid in class_a if sid not in FIXED_PATTERNS}

    for s_index, (subject, owner) in enumerate(DEMO_SUBJECTS):
        exists = LectureSession.query.filter_by(
            subject=subject, course=DEMO_COURSE, division="A", term=term
        ).first()
        if exists:
            continue
        for i in range(LECTURES_PER_SUBJECT):
            opened = base + timedelta(days=i * 4 + s_index, hours=9)
            session = LectureSession(
                subject=subject,
                course=DEMO_COURSE,
                division="A",
                term=term,
                status="closed",
                opened_by=faculty[owner].id,
                opened_at=opened,
                closed_at=opened + timedelta(hours=1),
            )
            db.session.add(session)
            db.session.flush()
            created["sessions"] += 1
            for sid in class_a:
                if sid in FIXED_PATTERNS:
                    present = bool(FIXED_PATTERNS[sid][i])
                else:
                    present = rng.random() < random_profiles[sid]
                if present:
                    db.session.add(
                        Attendance(
                            student_id=sid,
                            session_id=session.id,
                            subject=subject,
                            status="Present",
                            date=opened.strftime("%Y-%m-%d"),
                            time=opened.strftime("%I:%M %p"),
                            marked_at=opened + timedelta(minutes=5),
                        )
                    )
                    created["attendance"] += 1

    if not Attendance.query.filter_by(student_id="DEMO004", session_id=None).first():
        for day in ("2025-11-03", "2025-11-04", "2025-11-05"):
            db.session.add(
                Attendance(
                    student_id="DEMO004",
                    subject="Python Programming",
                    status="Present",
                    date=day,
                    time="10:00 AM",
                )
            )
            created["attendance"] += 1
    db.session.commit()
    return created
