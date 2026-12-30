"""Shared route helpers: RBAC decorator, notifications, and Pillow image validation."""

from __future__ import annotations

import io
import uuid
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any

from flask import abort, flash, redirect, url_for
from flask_login import current_user, logout_user
from PIL import Image, UnidentifiedImageError
from werkzeug.datastructures import FileStorage

from models import Notification, User, db

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_FORMATS = {"JPEG": "jpg", "PNG": "png"}


class WorkflowError(ValueError):
    """Raised when a complaint workflow transition or ownership rule fails."""


def role_required(*roles: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Restrict access to authenticated, active users matching one of `roles`."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if not current_user.is_authenticated:
                return redirect(url_for("auth.login"))
            if not current_user.is_active:
                logout_user()
                flash("Your account has been deactivated. Please contact an administrator.", "danger")
                return redirect(url_for("auth.login"))
            if current_user.role not in roles:
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def dashboard_endpoint_for(role: str) -> str:
    """Return the home dashboard route name for a user role."""
    mapping = {
        "admin": "admin.dashboard",
        "staff": "staff.dashboard",
        "student": "student.dashboard",
    }
    return mapping.get(role, "auth.login")


def notify_user(user_id: int, message: str, complaint_id: int | None = None) -> Notification:
    """Create an in-app notification for a single user."""
    notif = Notification(user_id=user_id, complaint_id=complaint_id, message=message)
    db.session.add(notif)
    return notif


def notify_admins(message: str, complaint_id: int | None = None) -> None:
    """Notify all active administrators."""
    for admin in User.query.filter_by(role="admin", active=True).all():
        notify_user(admin.id, message, complaint_id=complaint_id)


def save_validated_image(file_storage: FileStorage | None, upload_folder: str) -> str | None:
    """Validate JPEG/PNG image <= 5 MB with Pillow and save to private uploads directory."""
    if file_storage is None or not file_storage.filename:
        return None

    raw_bytes = file_storage.read()
    if not raw_bytes:
        return None

    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Uploaded image exceeds the maximum allowed size of 5 MB.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img_check:
            fmt = (img_check.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                raise ValueError("Only JPEG and PNG image formats are allowed.")
            ext = ALLOWED_FORMATS[fmt]
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("Uploaded file is not a valid JPEG or PNG image.") from exc

    target_dir = Path(upload_folder)
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.{ext}"
    (target_dir / filename).write_bytes(raw_bytes)
    return filename
