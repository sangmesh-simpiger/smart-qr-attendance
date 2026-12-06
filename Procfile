web: flask --app app upgrade-db --no-backup && gunicorn --bind 0.0.0.0:$PORT --workers ${WEB_CONCURRENCY:-2} "app:create_app()"
