import click
from flask import current_app
from werkzeug.security import generate_password_hash

import ml
from models import LectureSession, User, db
from schema import backup_sqlite, upgrade_schema
from seed import seed_demo


def register_commands(app):
    @app.cli.command("upgrade-db")
    @click.option("--backup/--no-backup", default=True, help="Copy a SQLite file before changing it.")
    def upgrade_db(backup):
        if backup:
            target = backup_sqlite(db.engine)
            if target:
                click.echo(f"Backup written to {target}")
        actions = upgrade_schema(db.engine)
        for action in actions:
            click.echo(action)
        click.echo("Schema is up to date." if not actions else "Schema upgraded.")

    @app.cli.command("seed-demo")
    @click.option("--allow-production", is_flag=True, help="Required to seed when APP_ENV=production.")
    def seed_demo_command(allow_production):
        if current_app.config["PRODUCTION"] and not allow_production:
            raise click.ClickException("Refusing to seed demo data in production without --allow-production.")
        db.create_all()
        created = seed_demo(current_app.config["DEMO_PASSWORD"], current_app.config["CURRENT_TERM"])
        click.echo(f"Demo data ready (fictional): {created}")
        click.echo("Logins: demo.admin, demo.mehta, demo.iyer, demo001 ... demo012")

    @app.cli.command("create-user")
    @click.option("--username", prompt=True)
    @click.option("--role", type=click.Choice(["admin", "faculty"]), prompt=True)
    @click.option("--name", "display_name", prompt="Display name")
    @click.password_option()
    def create_user(username, role, display_name, password):
        username = username.strip().lower()
        if len(password) < 8:
            raise click.ClickException("Password must be at least 8 characters.")
        if User.query.filter_by(username=username).first():
            raise click.ClickException("That username already exists.")
        db.session.add(
            User(username=username, role=role, display_name=display_name, password_hash=generate_password_hash(password))
        )
        db.session.commit()
        click.echo(f"Created {role} {username}")

    @app.cli.command("train-model")
    @click.option("--demo-synthetic", is_flag=True, help="Train on generated demo data, clearly labeled as synthetic.")
    def train_model(demo_synthetic):
        try:
            import sklearn
        except ImportError:
            raise click.ClickException("scikit-learn is not installed. Run: pip install -r requirements-ml.txt")
        if demo_synthetic:
            examples, source = ml.synthetic_examples(), "synthetic"
            click.echo("Using synthetic DEMO data. The saved model will be labeled as a demo.")
        else:
            examples, source = ml.collect_real_examples(current_app.config["CURRENT_TERM"]), "real"
            ok, reason = ml.check_suitability(examples)
            if not ok:
                click.echo(f"Not training: {reason}")
                click.echo("Rule-based Attendance Insights stay active. Use --demo-synthetic to try the ML flow.")
                return
        ok, reason = ml.check_suitability(examples)
        if not ok:
            raise click.ClickException(reason)
        model, meta = ml.train_and_evaluate(examples, source)
        ml.save_bundle(model, meta, current_app.config["MODEL_PATH"])
        click.echo(f"Train terms: {meta['train_terms']}  Held-out terms: {meta['test_terms']}")
        click.echo(f"Train rows: {meta['n_train']}  Held-out rows: {meta['n_test']}")
        for key, value in meta["metrics"].items():
            click.echo(f"{key}: {value}")
        click.echo(f"Saved to {current_app.config['MODEL_PATH']}")
