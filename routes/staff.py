"""Maintenance staff views: worklist, task detail, progress notes, and resolution submission."""

from __future__ import annotations

from datetime import datetime

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, Optional

from models import ActivityHistory, Building, Complaint, db, utc_now
from routes import WorkflowError, notify_admins, notify_user, role_required, save_validated_image

staff_bp = Blueprint("staff", __name__, url_prefix="/staff")


def _strip(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) else value


class StartWorkForm(FlaskForm):
    notes = TextAreaField(
        "Initial inspection note (optional)",
        filters=[_strip],
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Start work")


class ProgressNoteForm(FlaskForm):
    notes = TextAreaField(
        "Progress note",
        filters=[_strip],
        validators=[
            DataRequired(message="Progress note cannot be empty."),
            Length(min=1, max=500, message="Progress note must be 1 to 500 characters."),
        ],
    )
    submit = SubmitField("Add update")


class ResolveComplaintForm(FlaskForm):
    resolution_notes = TextAreaField(
        "Resolution note *",
        filters=[_strip],
        validators=[
            DataRequired(message="Resolution note is required."),
            Length(min=10, max=1000, message="Resolution note must be 10 to 1,000 characters."),
        ],
    )
    completion_photo = FileField(
        "Completion photo (optional)",
        validators=[Optional(), FileAllowed(["jpg", "jpeg", "png"], "JPEG or PNG images only.")],
    )
    submit = SubmitField("Mark as resolved")


def _get_assigned_complaint(complaint_id: int) -> Complaint:
    complaint = db.get_or_404(Complaint, complaint_id)
    if complaint.assigned_staff_id != current_user.id:
        abort(403)
    return complaint


@staff_bp.get("/dashboard")
@role_required("staff")
def dashboard():
    q = (request.args.get("q") or "").strip()
    view = (request.args.get("view") or "active").strip()
    status_filter = (request.args.get("status") or ("completed" if view == "completed" else "active")).strip()

    query = Complaint.query.join(Building, Complaint.building_id == Building.id).filter(
        Complaint.assigned_staff_id == current_user.id
    )
    if q:
        like_term = f"%{q}%"
        query = query.filter(
            (Complaint.reference_code.ilike(like_term))
            | (Complaint.location_detail.ilike(like_term))
            | (Building.name.ilike(like_term))
            | (Complaint.title.ilike(like_term))
        )

    if status_filter == "active":
        query = query.filter(Complaint.status.in_(["Assigned", "In progress"]))
    elif status_filter == "completed":
        query = query.filter(Complaint.status.in_(["Resolved", "Closed"]))
    elif status_filter in {"Assigned", "In progress", "Resolved", "Closed"}:
        query = query.filter(Complaint.status == status_filter)

    complaints = query.order_by(Complaint.updated_at.desc(), Complaint.id.desc()).all()

    all_assigned = Complaint.query.filter_by(assigned_staff_id=current_user.id).all()
    now = utc_now()
    today_start = datetime(now.year, now.month, now.day)
    resolved_today_count = ActivityHistory.query.filter(
        ActivityHistory.actor_id == current_user.id,
        ActivityHistory.action == "Repair Resolved",
        ActivityHistory.created_at >= today_start,
    ).count()

    stats = {
        "assigned": sum(1 for c in all_assigned if c.status == "Assigned"),
        "in_progress": sum(1 for c in all_assigned if c.status == "In progress"),
        "resolved_today": resolved_today_count,
    }

    return render_template(
        "staff/dashboard.html",
        complaints=complaints,
        stats=stats,
        q=q,
        status_filter=status_filter,
        view=view,
    )


@staff_bp.get("/complaints/<int:complaint_id>")
@role_required("staff")
def complaint_detail(complaint_id: int):
    complaint = _get_assigned_complaint(complaint_id)
    started_event = next(
        (h for h in reversed(complaint.history) if h.action == "Repair Started"),
        None,
    )
    assignment_note = next(
        (
            h.notes
            for h in reversed(complaint.history)
            if h.action in {"Worker Assigned", "Complaint Reassigned"}
        ),
        None,
    )
    return render_template(
        "staff/complaint_detail.html",
        complaint=complaint,
        started_event=started_event,
        assignment_note=assignment_note,
        start_form=StartWorkForm(),
        note_form=ProgressNoteForm(),
        resolve_form=ResolveComplaintForm(),
    )


@staff_bp.post("/complaints/<int:complaint_id>/start")
@role_required("staff")
def start(complaint_id: int):
    complaint = _get_assigned_complaint(complaint_id)
    form = StartWorkForm()
    if form.validate_on_submit():
        try:
            if complaint.status != "Assigned":
                raise WorkflowError(
                    f"Cannot start repair when complaint status is '{complaint.status}'."
                )
            complaint.status = "In progress"
            complaint.updated_at = utc_now()
            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action="Repair Started",
                    from_status="Assigned",
                    to_status="In progress",
                    notes=(form.notes.data or "").strip()
                    or "Maintenance staff started repair work.",
                )
            )
            notify_user(
                complaint.student_id,
                f"Work has started on your complaint {complaint.reference_code}.",
                complaint_id=complaint.id,
            )
            db.session.commit()
            flash(f"Repair started for {complaint.reference_code}.", "success")
        except WorkflowError as exc:
            flash(str(exc), "danger")
    return redirect(url_for("staff.complaint_detail", complaint_id=complaint.id))


@staff_bp.post("/complaints/<int:complaint_id>/note")
@role_required("staff")
def add_note(complaint_id: int):
    complaint = _get_assigned_complaint(complaint_id)
    form = ProgressNoteForm()
    if form.validate_on_submit():
        try:
            if complaint.status != "In progress":
                raise WorkflowError(
                    "Progress notes can only be added while status is 'In progress'."
                )
            complaint.updated_at = utc_now()
            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action="Progress Note Added",
                    from_status="In progress",
                    to_status="In progress",
                    notes=form.notes.data,
                )
            )
            db.session.commit()
            flash("Progress note added.", "success")
        except WorkflowError as exc:
            flash(str(exc), "danger")
    else:
        flash("Progress note must be 1 to 500 characters.", "danger")
    return redirect(url_for("staff.complaint_detail", complaint_id=complaint.id))


@staff_bp.post("/complaints/<int:complaint_id>/resolve")
@role_required("staff")
def resolve(complaint_id: int):
    complaint = _get_assigned_complaint(complaint_id)
    form = ResolveComplaintForm()
    if form.validate_on_submit():
        photo_filename = None
        if form.completion_photo.data and getattr(form.completion_photo.data, "filename", ""):
            try:
                photo_filename = save_validated_image(
                    form.completion_photo.data, current_app.config["UPLOAD_FOLDER"]
                )
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("staff.complaint_detail", complaint_id=complaint.id))

        try:
            if complaint.status != "In progress":
                raise WorkflowError(
                    f"Cannot mark resolved from status '{complaint.status}'. Start repair first."
                )
            clean_notes = form.resolution_notes.data
            complaint.status = "Resolved"
            complaint.resolution_notes = clean_notes
            if photo_filename:
                complaint.completion_photo_filename = photo_filename
            complaint.resolved_at = utc_now()
            complaint.updated_at = utc_now()
            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action="Repair Resolved",
                    from_status="In progress",
                    to_status="Resolved",
                    notes=clean_notes,
                    photo_filename=photo_filename,
                )
            )
            notify_user(
                complaint.student_id,
                f"Complaint {complaint.reference_code} is marked Resolved. Please verify the repair.",
                complaint_id=complaint.id,
            )
            notify_admins(
                f"Complaint {complaint.reference_code} resolved by {current_user.name}; awaiting student verification.",
                complaint_id=complaint.id,
            )
            db.session.commit()
            flash(
                f"Complaint {complaint.reference_code} marked as Resolved. Student notified.",
                "success",
            )
        except WorkflowError as exc:
            flash(str(exc), "danger")
    else:
        flash("Please provide a resolution note (10 to 1,000 characters) and a valid image.", "danger")
    return redirect(url_for("staff.complaint_detail", complaint_id=complaint.id))
