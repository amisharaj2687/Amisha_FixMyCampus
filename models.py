"""SQLAlchemy database instance and models for FixMyCampus."""

from __future__ import annotations

from datetime import UTC, datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utc_now() -> datetime:
    """Return naive UTC datetime compatible with SQLite."""
    return datetime.now(UTC).replace(tzinfo=None)


class User(UserMixin, db.Model):
    """Student, maintenance staff, and admin user accounts."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student", index=True)
    department_or_specialty = db.Column(db.String(120), nullable=True)
    phone = db.Column(db.String(30), nullable=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    submitted_complaints = db.relationship(
        "Complaint",
        foreign_keys="Complaint.student_id",
        back_populates="student",
        lazy="dynamic",
    )
    assigned_complaints = db.relationship(
        "Complaint",
        foreign_keys="Complaint.assigned_staff_id",
        back_populates="assigned_staff",
        lazy="dynamic",
    )
    notifications = db.relationship(
        "Notification",
        back_populates="user",
        order_by="Notification.created_at.desc()",
        lazy="dynamic",
    )

    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return bool(self.active)

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)


class Category(db.Model):
    """Maintenance service categories."""

    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    description = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    complaints = db.relationship("Complaint", back_populates="category", lazy="dynamic")


class Building(db.Model):
    """Campus building catalog."""

    __tablename__ = "buildings"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    code = db.Column(db.String(20), unique=True, nullable=False)
    description = db.Column(db.String(255), nullable=True)

    complaints = db.relationship("Complaint", back_populates="building", lazy="dynamic")


class Complaint(db.Model):
    """Main campus maintenance complaint record."""

    __tablename__ = "complaints"

    id = db.Column(db.Integer, primary_key=True)
    reference_code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=False)
    location_detail = db.Column(db.String(160), nullable=False)

    building_id = db.Column(db.Integer, db.ForeignKey("buildings.id"), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("categories.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    assigned_staff_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)

    priority = db.Column(db.String(20), nullable=False, default="Medium")
    status = db.Column(db.String(30), nullable=False, default="Pending", index=True)

    photo_filename = db.Column(db.String(255), nullable=True)
    resolution_notes = db.Column(db.Text, nullable=True)
    completion_photo_filename = db.Column(db.String(255), nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)
    resolved_at = db.Column(db.DateTime, nullable=True)
    closed_at = db.Column(db.DateTime, nullable=True)

    building = db.relationship("Building", back_populates="complaints")
    category = db.relationship("Category", back_populates="complaints")
    student = db.relationship(
        "User", foreign_keys=[student_id], back_populates="submitted_complaints"
    )
    assigned_staff = db.relationship(
        "User", foreign_keys=[assigned_staff_id], back_populates="assigned_complaints"
    )
    history = db.relationship(
        "ActivityHistory",
        back_populates="complaint",
        order_by="ActivityHistory.created_at.asc(), ActivityHistory.id.asc()",
        cascade="all, delete-orphan",
    )
    notifications = db.relationship(
        "Notification",
        back_populates="complaint",
        cascade="all, delete-orphan",
    )
    feedback = db.relationship(
        "Feedback",
        back_populates="complaint",
        uselist=False,
        cascade="all, delete-orphan",
    )


class ActivityHistory(db.Model):
    """Permanent timeline of every status change, note, assignment, and upload."""

    __tablename__ = "activity_history"

    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(
        db.Integer, db.ForeignKey("complaints.id"), nullable=False, index=True
    )
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    action = db.Column(db.String(60), nullable=False)
    from_status = db.Column(db.String(30), nullable=True)
    to_status = db.Column(db.String(30), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    photo_filename = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    complaint = db.relationship("Complaint", back_populates="history")
    actor = db.relationship("User")


class Notification(db.Model):
    """In-app notifications tied to user and complaint."""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey("complaints.id"), nullable=True)
    message = db.Column(db.String(300), nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    user = db.relationship("User", back_populates="notifications")
    complaint = db.relationship("Complaint", back_populates="notifications")


class Feedback(db.Model):
    """Student rating and comment — at most one record per complaint."""

    __tablename__ = "feedback"

    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(
        db.Integer, db.ForeignKey("complaints.id"), unique=True, nullable=False
    )
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    complaint = db.relationship("Complaint", back_populates="feedback")
    student = db.relationship("User")
