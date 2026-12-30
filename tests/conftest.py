"""Shared pytest fixtures for FixMyCampus."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from app import TestConfig, create_app
from models import db as _db
from seed import seed_initial_data


@pytest.fixture()
def app(tmp_path: Path):
    class IsolatedTestConfig(TestConfig):
        UPLOAD_FOLDER = str(tmp_path / "uploads")

    application = create_app(IsolatedTestConfig, auto_seed=False)
    with application.app_context():
        _db.create_all()
        seed_initial_data()
        yield application
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def login_as(client, email: str, password: str):
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )


def make_png_bytes(color: tuple[int, int, int] = (30, 120, 200)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=color)
    img.save(buf, format="PNG")
    return buf.getvalue()

