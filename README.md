# Smart QR Attendance
Live demo: https://qr-attendance-pc7j.onrender.com (first load may take about a minute)

Lecture-based attendance with QR codes. Faculty open a lecture, scan student QR codes with a phone camera, and close the lecture. Students see their percentage, recent attendance and a rule-based risk indicator. An optional logistic regression model can add a forecast.

Stack: Python, Flask, Flask-SQLAlchemy, SQLite (local) or PostgreSQL (cloud), Jinja, plain CSS and JavaScript.

All bundled demo data is fictional.

## Features

- Session-based login with hashed passwords. Roles: admin, faculty, student. Permissions are enforced on the server.
- CSRF protection on every POST, including the scan request.
- Faculty open and close a lecture for a subject and class. Each scan is saved against that lecture.
- One attendance row per student per lecture, enforced by a database unique constraint.
- Percentages use completed lectures of the student's class in the current term. With zero completed lectures the app shows "No completed lectures".
- Attendance Insights: current percentage, attended X of the last 5 lectures, lectures needed in a row to reach 75%, and a rule-based risk label with reasons.
- Old records without a lecture are shown as historical entries and never counted in percentages.
- Light and dark theme. Follows the device on first visit, then remembers the choice in localStorage.
- Mobile scanner with clear messages for camera permission, invalid QR, successful scan, duplicate scan and closed lecture, plus a manual ID fallback.
- Student QR codes are always black on white.

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
flask --app app seed-demo
flask --app app run
```

On Windows use `.venv\Scripts\activate` and `copy .env.example .env`.

Open http://127.0.0.1:5000. With `DEMO_MODE=1` the login page lists the demo accounts.

| Role | Username | Password |
| --- | --- | --- |
| Admin | `demo.admin` | `demo1234` |
| Faculty | `demo.mehta`, `demo.iyer` | `demo1234` |
| Student | `demo001` to `demo012` | `demo1234` |

Browsers allow the camera on `localhost` and on HTTPS only. To test the scanner from a phone against your laptop, use an HTTPS tunnel.

Debug mode is never enabled in code. Use `flask --app app run --debug` locally if you want it.

## Demo seeding

`seed-demo` is the only way demo data is created. It is idempotent and refuses to run when `APP_ENV=production` unless you pass `--allow-production`.

It creates one admin, two faculty, twelve students (`DEMO001` to `DEMO012`), 30 completed lectures for one class, and a few historical records. `DEMO002` is deliberately flagged "Attended 2 of the last 5 lectures". Class B has no lectures, so it shows "No completed lectures".

## Create a real admin or faculty account

```bash
flask --app app create-user
```

Students are added by an admin on the Admin page, which also creates their login. Admins can reset a student password from the Edit page.

## Upgrading an existing database

The old schema has `student` and `attendance` without lecture sessions. Upgrade it in place:

```bash
flask --app app upgrade-db
```

For SQLite this first copies the file to `<name>.backup-<timestamp>.db`. Then it creates the new tables, adds `subject`, `time`, `session_id` and `marked_at` to `attendance`, and adds a unique index on `(session_id, student_id)`. It is safe to run repeatedly and also works on PostgreSQL.

Existing attendance rows are kept with `session_id` empty. They display as historical entries and are excluded from percentages, because they cannot be tied to a lecture reliably.

Students from the old database have no login yet. Set a password for each on the Admin page (Edit).

This project does not use Alembic. `upgrade-db` handles this one migration. If the schema keeps changing, move to Flask-Migrate.

## Tests

```bash
pytest
```

Covered: login and role permissions, students only seeing their own records, CSRF rejection, QR image generation (white background), scan saving, duplicate prevention in the app and in the database, percentage maths, zero-lecture case, historical records, legacy database upgrade, production config, PostgreSQL URL handling, ML training and demo seeding.

## Attendance Insights and the optional ML model

The rule-based insights need nothing extra. Risk levels:

- High: overall below 60%, or 2 or fewer of the last 5 lectures attended.
- Medium: overall below 75%, or 3 of the last 5.
- Low: otherwise. Under 3 completed lectures it says "Too early to judge".

The ML forecast is optional and off until a model file exists.

```bash
pip install -r requirements-ml.txt
flask --app app train-model
```

The command trains only if real history is suitable: at least 3 finished terms, 200 labeled examples, and enough of each outcome in both the training and held-out terms. Otherwise it prints why and stops. "Finished" means any term other than `CURRENT_TERM`, so set term names that sort in time order, for example `2026-H1`.

What the model predicts: whether a student finishes a subject below 75%, from data available at a checkpoint halfway through the term (percentage so far, last-5 rate, current absence streak, lectures so far). The latest term or terms are held out for evaluation. It reports accuracy, precision, recall, F1, ROC AUC and a majority-class baseline.

To try the flow without real history:

```bash
flask --app app train-model --demo-synthetic
```

This uses generated data. The page then shows "Demo model · trained on synthetic data". Never present those numbers as real performance.

Model files are ignored by git (`models/*.joblib`). Only load model files you created yourself.

With no model the student page is titled "Attendance Insights".

## Configuration

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `development` or `production`. Production requires `SECRET_KEY`, uses secure cookies, redirects HTTP to HTTPS and sends HSTS. |
| `SECRET_KEY` | Signs the session cookie. |
| `DATABASE_URL` | PostgreSQL URL. Empty means SQLite at `instance/database.db`. `postgres://` and `postgresql://` are accepted. |
| `CURRENT_TERM` | Term label stamped on new lectures and used for percentages. |
| `DISPLAY_TZ` | Time zone for display. Default `Asia/Kolkata`. |
| `DEMO_MODE` | `1` shows demo logins on the login page. |
| `DEMO_PASSWORD` | Password used by `seed-demo`. |
| `AUTO_CREATE_DB` | Creates missing tables on start. Default on locally, off in production. |
| `MODEL_PATH` | Location of the optional model file. |

Generate a secret:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## Deploy to Render with PostgreSQL (Neon)

Render's own free PostgreSQL expires 30 days after creation, so this setup keeps the web app on Render and the database on Neon's free plan. Check both pricing pages before you start, because free plans change.

Production start command (binds to the host `PORT`):

```bash
flask --app app upgrade-db --no-backup && gunicorn --bind 0.0.0.0:$PORT --workers 2 "app:create_app()"
```

Render serves the site over HTTPS, which the camera scanner needs. The app trusts Render's proxy headers and redirects plain HTTP to HTTPS. A free Render service sleeps after 15 minutes without traffic, so the first request afterwards takes about a minute.

Steps:

1. Push this project to a GitHub repository. `.env`, `*.db`, `instance/`, `models/*.joblib` and `__pycache__/` are ignored.
2. Create a Neon project and copy its connection string (starts with `postgresql://`).
3. In Render choose New, then Blueprint, and select the repository. Render reads `render.yaml`.
4. When Render asks for `DATABASE_URL`, paste the Neon connection string. `SECRET_KEY` is generated automatically.
5. After the first deploy, open `https://<your-service>.onrender.com/healthz`. It should return `ok`.
6. From your own machine, using the same Neon connection string:

```bash
set DATABASE_URL=<neon connection string>
flask --app app upgrade-db --no-backup
flask --app app create-user
flask --app app seed-demo
```

On macOS or Linux use `export DATABASE_URL=...` instead of `set`.

`render.yaml` sets `DEMO_MODE=1`, so the login page lists the fictional demo accounts. Set it to `0` on a service that holds real data.

## Known limits

- QR codes contain the plain student ID, as before. A screenshot of a QR code can be reused by anyone who gets it.
- There is no login rate limiting. Add it before exposing real accounts.
- Sessions are cookie based, so changing `SECRET_KEY` signs everyone out.
- Class means the course and division pair stored on each student.
