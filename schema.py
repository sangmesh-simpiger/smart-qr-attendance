import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, text

from models import db

NEW_ATTENDANCE_COLUMNS = [
    ("subject", "VARCHAR(50)"),
    ("time", "VARCHAR(20)"),
    ("session_id", "INTEGER REFERENCES lecture_session (id)"),
    ("marked_at", None),
]


def backup_sqlite(engine):
    if engine.dialect.name != "sqlite" or not engine.url.database:
        return None
    source = Path(engine.url.database)
    if not source.exists():
        return None
    target = source.with_name(f"{source.stem}.backup-{datetime.now():%Y%m%d-%H%M%S}{source.suffix}")
    shutil.copy2(source, target)
    return target


def has_unique_on(inspector, table, columns):
    for constraint in inspector.get_unique_constraints(table):
        if list(constraint["column_names"]) == columns:
            return True
    for index in inspector.get_indexes(table):
        if index.get("unique") and list(index["column_names"]) == columns:
            return True
    return False


def upgrade_schema(engine):
    actions = []
    db.create_all()
    inspector = inspect(engine)
    if "attendance" not in inspector.get_table_names():
        return actions
    existing = {c["name"] for c in inspector.get_columns("attendance")}
    timestamp_type = db.DateTime().compile(dialect=engine.dialect)
    with engine.begin() as conn:
        for name, ddl in NEW_ATTENDANCE_COLUMNS:
            if name in existing:
                continue
            ddl = ddl or str(timestamp_type)
            conn.execute(text(f'ALTER TABLE attendance ADD COLUMN "{name}" {ddl}'))
            actions.append(f"attendance: added column {name}")
        if not has_unique_on(inspect(conn), "attendance", ["session_id", "student_id"]):
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX uq_attendance_session_student "
                    "ON attendance (session_id, student_id)"
                )
            )
            actions.append("attendance: added unique index on (session_id, student_id)")
    return actions
