from dataclasses import dataclass

from models import Attendance, LectureSession

TARGET = 75


def classes_needed(attended, total, target=TARGET):
    numerator = target * total - 100 * attended
    needed = -((-numerator) // (100 - target))
    return max(0, needed)


def rule_risk(total, attended, flags, target=TARGET):
    if total == 0:
        return {"level": "none", "label": "No data yet", "reasons": ["No completed lectures"]}
    last = flags[-5:]
    last_attended = sum(last)
    percent = 100 * attended / total
    if total < 3:
        return {
            "level": "none",
            "label": "Too early to judge",
            "reasons": [f"Only {total} completed lecture{'s' if total != 1 else ''} so far."],
        }
    level = "low"
    reasons = []
    if percent < 60:
        level = "high"
        reasons.append(f"Overall attendance is {percent:.1f}%, well below the {target}% target.")
    elif percent < target:
        level = "medium"
        reasons.append(f"Overall attendance is {percent:.1f}%, below the {target}% target.")
    if len(last) == 5 and last_attended <= 2:
        level = "high"
        reasons.append(f"Attended {last_attended} of the last {len(last)} lectures.")
    elif len(last) == 5 and last_attended == 3:
        if level == "low":
            level = "medium"
        reasons.append(f"Attended {last_attended} of the last {len(last)} lectures.")
    if not reasons:
        reasons.append(
            f"Attendance is {percent:.1f}% and {last_attended} of the last {len(last)} lectures were attended."
        )
    return {"level": level, "label": level.capitalize(), "reasons": reasons}


@dataclass
class SubjectStats:
    subject: str
    flags: list

    @property
    def total(self):
        return len(self.flags)

    @property
    def attended(self):
        return sum(self.flags)

    @property
    def percent(self):
        if self.total == 0:
            return None
        return round(100 * self.attended / self.total, 1)

    @property
    def last_flags(self):
        return self.flags[-5:]

    @property
    def last_attended(self):
        return sum(self.last_flags)

    @property
    def needed(self):
        if self.total == 0:
            return None
        return classes_needed(self.attended, self.total)

    @property
    def risk(self):
        return rule_risk(self.total, self.attended, self.flags)


@dataclass
class Insights:
    overall: SubjectStats
    subjects: list
    sessions: list
    attended_ids: set


def completed_sessions(course, division, term):
    return (
        LectureSession.query.filter_by(course=course, division=division, term=term, status="closed")
        .order_by(LectureSession.closed_at, LectureSession.id)
        .all()
    )


def student_insights(student, term):
    sessions = completed_sessions(student.course, student.division, term)
    ids = [s.id for s in sessions]
    attended = set()
    if ids:
        rows = Attendance.query.filter(
            Attendance.student_id == student.id,
            Attendance.session_id.in_(ids),
            Attendance.status == "Present",
        ).all()
        attended = {r.session_id for r in rows}
    by_subject = {}
    for s in sessions:
        by_subject.setdefault(s.subject, []).append(s.id in attended)
    subjects = [SubjectStats(name, flags) for name, flags in sorted(by_subject.items())]
    overall = SubjectStats("Overall", [s.id in attended for s in sessions])
    return Insights(overall, subjects, sessions, attended)
