"""Database wiring for the Payroll service.

Reads DATABASE_URL (Neon connection string) from the environment. Each
service shares the same Neon database but owns its own tables and its own
Alembic version table (alembic_version_payroll).
"""
from __future__ import annotations

import os
from urllib.parse import urlparse, urlunparse, urlencode, parse_qs

from flask import Flask
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()


def _ensure_ssl(url: str) -> str:
    parsed = urlparse(url)
    params = parse_qs(parsed.query, keep_blank_values=True)
    if "sslmode" not in params:
        params["sslmode"] = ["require"]
    return urlunparse(parsed._replace(query=urlencode({k: v[0] for k, v in params.items()})))


def get_database_url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if url:
        return _ensure_ssl(url)
    host = os.environ.get("DB_HOST", "localhost")
    port = os.environ.get("DB_PORT", "5432")
    name = os.environ.get("DB_NAME", "erp_database")
    user = os.environ.get("DB_USER", "erp_user")
    password = os.environ.get("DB_PASSWORD", "")
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


def init_db(app: Flask) -> None:
    app.config["SQLALCHEMY_DATABASE_URI"] = get_database_url()
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
    }
    db.init_app(app)
    migrate.init_app(app, db)
