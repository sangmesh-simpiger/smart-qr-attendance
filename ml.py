import random
from datetime import datetime, timezone
from pathlib import Path

from models import Attendance, LectureSession, Student

FEATURES = ["pct_so_far", "last5_rate", "absent_streak", "lectures_so_far"]
CHECKPOINT_FRACTION = 0.5
MIN_EXAMPLES = 200
MIN_TERMS = 3
MIN_TRAIN_PER_CLASS = 20
MIN_TEST_PER_CLASS = 5
MIN_LECTURES_FOR_PREDICTION = 5


def feature_vector(flags):
    n = len(flags)
    last = flags[-5:]
    streak = 0
    for flag in reversed(flags):
        if flag:
            break
        streak += 1
    return [100 * sum(flags) / n, sum(last) / len(last), streak, n]


def make_example(term, flags):
    n = len(flags)
    if n < 10:
        return None
    checkpoint = max(MIN_LECTURES_FOR_PREDICTION, int(n * CHECKPOINT_FRACTION))
    return {
        "term": term,
        "features": feature_vector(flags[:checkpoint]),
        "label": int(sum(flags) * 4 < n * 3),
    }


def collect_real_examples(current_term):
    sessions = (
        LectureSession.query.filter(LectureSession.status == "closed", LectureSession.term != current_term)
        .order_by(LectureSession.closed_at, LectureSession.id)
        .all()
    )
    if not sessions:
        return []
    present = {}
    ids = [s.id for s in sessions]
    for row in Attendance.query.filter(Attendance.session_id.in_(ids), Attendance.status == "Present"):
        present.setdefault(row.session_id, set()).add(row.student_id)
    groups = {}
    for s in sessions:
        groups.setdefault((s.term, s.course, s.division, s.subject), []).append(s)
    examples = []
    for (term, course, division, _subject), group in groups.items():
        for student in Student.query.filter_by(course=course, division=division):
            flags = [student.id in present.get(s.id, set()) for s in group]
            example = make_example(term, flags)
            if example:
                examples.append(example)
    return examples


def split_by_term(examples):
    terms = sorted({e["term"] for e in examples})
    test_count = max(1, round(len(terms) * 0.25))
    test_terms = terms[-test_count:]
    train = [e for e in examples if e["term"] not in test_terms]
    test = [e for e in examples if e["term"] in test_terms]
    return train, test, terms[:-test_count], test_terms


def check_suitability(examples):
    terms = {e["term"] for e in examples}
    if len(terms) < MIN_TERMS:
        return False, f"Need at least {MIN_TERMS} completed terms, found {len(terms)}."
    if len(examples) < MIN_EXAMPLES:
        return False, f"Need at least {MIN_EXAMPLES} labeled examples, found {len(examples)}."
    train, test, _, _ = split_by_term(examples)
    for name, rows, minimum in (("training", train, MIN_TRAIN_PER_CLASS), ("held-out", test, MIN_TEST_PER_CLASS)):
        positives = sum(r["label"] for r in rows)
        negatives = len(rows) - positives
        if positives < minimum or negatives < minimum:
            return False, f"The {name} terms need at least {minimum} examples of each outcome."
    return True, "ok"


def synthetic_examples(seed=7, terms=5, students_per_term=80):
    rng = random.Random(seed)
    examples = []
    for t in range(terms):
        term = f"DEMO-{2022 + t // 2}-H{t % 2 + 1}"
        lectures = rng.randint(24, 36)
        for _ in range(students_per_term):
            base = min(0.98, max(0.3, rng.betavariate(5, 2)))
            drift = rng.uniform(-0.2, 0.1)
            flags = [
                rng.random() < min(0.99, max(0.05, base + drift * i / lectures)) for i in range(lectures)
            ]
            example = make_example(term, flags)
            if example:
                examples.append(example)
    return examples


def train_and_evaluate(examples, source):
    import joblib
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score, roc_auc_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    train, test, train_terms, test_terms = split_by_term(examples)
    x_train = [e["features"] for e in train]
    y_train = [e["label"] for e in train]
    x_test = [e["features"] for e in test]
    y_test = [e["label"] for e in test]
    model = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=1000))
    model.fit(x_train, y_train)
    predicted = model.predict(x_test)
    probabilities = model.predict_proba(x_test)[:, 1]
    majority = int(sum(y_train) * 2 >= len(y_train))
    metrics = {
        "accuracy": round(float(accuracy_score(y_test, predicted)), 3),
        "precision": round(float(precision_score(y_test, predicted, zero_division=0)), 3),
        "recall": round(float(recall_score(y_test, predicted, zero_division=0)), 3),
        "f1": round(float(f1_score(y_test, predicted, zero_division=0)), 3),
        "roc_auc": round(float(roc_auc_score(y_test, probabilities)), 3),
        "baseline_accuracy": round(float(accuracy_score(y_test, [majority] * len(y_test))), 3),
    }
    meta = {
        "source": source,
        "synthetic": source == "synthetic",
        "features": FEATURES,
        "train_terms": train_terms,
        "test_terms": test_terms,
        "n_train": len(train),
        "n_test": len(test),
        "metrics": metrics,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return model, meta


def save_bundle(model, meta, path):
    import joblib

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "meta": meta}, path)


def load_bundle(path):
    path = Path(path)
    if not path.exists():
        return None
    try:
        import joblib

        bundle = joblib.load(path)
    except Exception:
        return None
    if not isinstance(bundle, dict) or "model" not in bundle or "meta" not in bundle:
        return None
    return bundle


def predict_risk(bundle, flags):
    if bundle is None or len(flags) < MIN_LECTURES_FOR_PREDICTION:
        return None
    return float(bundle["model"].predict_proba([feature_vector(flags)])[0][1])
