"""Student views: dashboard, submit complaint, verify/reopen repairs, and feedback."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, NumberRange, Optional

from models import ActivityHistory, Building, Category, Complaint, Feedback, Notification, db, utc_now
from routes import WorkflowError, notify_admins, notify_user, role_required, save_validated_image

student_bp = Blueprint("student", __name__, url_prefix="/student")


def _strip(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) else value


class ComplaintForm(FlaskForm):
    title = StringField(
        "Short title *",
        filters=[_strip],
        validators=[
            DataRequired(message="Short title is required."),
            Length(min=5, max=100, message="Short title must be 5 to 100 characters."),
        ],
    )
    category_id = SelectField("Category *", coerce=int, validators=[DataRequired()])
    building_id = SelectField("Building *", coerce=int, validators=[DataRequired()])
    location_detail = StringField(
        "Room or area *",
        filters=[_strip],
        validators=[
            DataRequired(message="Room or area is required."),
            Length(min=1, max=80, message="Room or area must be 1 to 80 characters."),
        ],
    )
    description = TextAreaField(
        "Description *",
        filters=[_strip],
        validators=[
            DataRequired(message="Description is required."),
            Length(min=10, max=1000, message="Description must be 10 to 1,000 characters."),
        ],
    )
    photo = FileField(
        "Photo (optional)",
        validators=[Optional(), FileAllowed(["jpg", "jpeg", "png"], "JPEG or PNG images only.")],
    )
    submit = SubmitField("Submit complaint")


class ConfirmRepairForm(FlaskForm):
    rating = SelectField(
        "Rating (optional)",
        choices=[
            ("", "No rating"),
            ("5", "5 - Excellent"),
            ("4", "4 - Good"),
            ("3", "3 - Satisfactory"),
            ("2", "2 - Poor"),
            ("1", "1 - Unsatisfactory"),
        ],
        default="",
        validators=[Optional()],
    )
    notes = TextAreaField(
        "Comment (optional)",
        filters=[_strip],
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Confirm repair")


class ReopenComplaintForm(FlaskForm):
    reason = TextAreaField(
        "What still needs attention? *",
        filters=[_strip],
        validators=[
            DataRequired(message="Please describe what still needs attention."),
            Length(min=5, max=500, message="Reason must be 5 to 500 characters."),
        ],
    )
    submit = SubmitField("Submit and reopen")


class FeedbackForm(FlaskForm):
    rating = SelectField(
        "Rating",
        coerce=int,
        choices=[
            (5, "5 - Excellent"),
            (4, "4 - Good"),
            (3, "3 - Satisfactory"),
            (2, "2 - Poor"),
            (1, "1 - Unsatisfactory"),
        ],
        validators=[DataRequired(), NumberRange(min=1, max=5)],
    )
    comment = TextAreaField("Comments", validators=[Optional(), Length(max=1000)])
    submit = SubmitField("Submit Feedback")


def _generate_reference_code() -> str:
    last = Complaint.query.order_by(Complaint.id.desc()).first()
    next_num = (last.id + 1) if last else 1
    return f"FMC-{next_num:04d}"


def _get_owned_complaint(complaint_id: int) -> Complaint:
    complaint = db.get_or_404(Complaint, complaint_id)
    if complaint.student_id != current_user.id:
        abort(403)
    return complaint


@student_bp.get("/dashboard")
@role_required("student")
def dashboard():
    q = (request.args.get("q") or "").strip()
    status_filter = (request.args.get("status") or "").strip()

    query = Complaint.query.filter_by(student_id=current_user.id)
    if q:
        like_term = f"%{q}%"
        query = query.filter(
            (Complaint.reference_code.ilike(like_term)) | (Complaint.title.ilike(like_term))
        )
    if status_filter:
        query = query.filter_by(status=status_filter)

    complaints = query.order_by(Complaint.updated_at.desc(), Complaint.id.desc()).all()
    all_mine = Complaint.query.filter_by(student_id=current_user.id).all()
    stats = {
        "total": len(all_mine),
        "open": sum(
            1 for c in all_mine if c.status in {"Pending", "Assigned", "In progress", "Reopened"}
        ),
        "awaiting_review": sum(1 for c in all_mine if c.status == "Resolved"),
        "closed": sum(1 for c in all_mine if c.status == "Closed"),
    }
    unread_count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()

    return render_template(
        "student/dashboard.html",
        complaints=complaints,
        stats=stats,
        unread_count=unread_count,
        q=q,
        status_filter=status_filter,
        has_filters=bool(q or status_filter),
    )


@student_bp.route("/complaints/new", methods=["GET", "POST"])
@role_required("student")
def new_complaint():
    form = ComplaintForm()
    categories = Category.query.filter_by(is_active=True).order_by(Category.name.asc()).all()
    buildings = Building.query.order_by(Building.name.asc()).all()
    form.category_id.choices = [(c.id, c.name) for c in categories]
    form.building_id.choices = [(b.id, b.name) for b in buildings]

    if form.validate_on_submit():
        selected_cat = db.session.get(Category, form.category_id.data)
        selected_bld = db.session.get(Building, form.building_id.data)
        if selected_cat is None or not selected_cat.is_active:
            form.category_id.errors.append("Please select an active maintenance category.")
            return render_template("student/new_complaint.html", form=form)
        if selected_bld is None:
            form.building_id.errors.append("Please select a valid campus building.")
            return render_template("student/new_complaint.html", form=form)

        photo_filename = None
        if form.photo.data and getattr(form.photo.data, "filename", ""):
            try:
                photo_filename = save_validated_image(
                    form.photo.data, current_app.config["UPLOAD_FOLDER"]
                )
            except ValueError as exc:
                form.photo.errors.append(str(exc))
                flash(str(exc), "danger")
                return render_template("student/new_complaint.html", form=form)

        complaint = Complaint(
            reference_code=_generate_reference_code(),
            title=form.title.data,
            description=form.description.data,
            location_detail=form.location_detail.data,
            building_id=selected_bld.id,
            category_id=selected_cat.id,
            student_id=current_user.id,
            priority="Medium",
            status="Pending",
            photo_filename=photo_filename,
        )
        db.session.add(complaint)
        db.session.flush()
        db.session.add(
            ActivityHistory(
                complaint_id=complaint.id,
                actor_id=current_user.id,
                action="Complaint Submitted",
                from_status=None,
                to_status="Pending",
                notes=f"Reported at {selected_bld.name}, {complaint.location_detail}.",
                photo_filename=photo_filename,
            )
        )
        notify_user(
            current_user.id,
            f"Receipt: Your complaint {complaint.reference_code} ({complaint.title}) has been received.",
            complaint_id=complaint.id,
        )
        notify_admins(
            f"New complaint {complaint.reference_code}: {complaint.title}",
            complaint_id=complaint.id,
        )
        db.session.commit()
        flash(f"Complaint {complaint.reference_code} submitted successfully!", "success")
        return redirect(url_for("student.complaint_detail", complaint_id=complaint.id))

    return render_template("student/new_complaint.html", form=form)


@student_bp.get("/complaints/<int:complaint_id>")
@role_required("student")
def complaint_detail(complaint_id: int):
    complaint = _get_owned_complaint(complaint_id)
    from models import utc_now

    today_str = utc_now().strftime("%Y-%m-%d")
    grouped_history: list[tuple[str, list[ActivityHistory]]] = []
    for item in complaint.history:
        day_raw = item.created_at.strftime("%Y-%m-%d")
        day_label = "Activity today" if day_raw == today_str else day_raw
        if not grouped_history or grouped_history[-1][0] != day_label:
            grouped_history.append((day_label, [item]))
        else:
            grouped_history[-1][1].append(item)

    return render_template(
        "student/complaint_detail.html",
        complaint=complaint,
        grouped_history=grouped_history,
        confirm_form=ConfirmRepairForm(),
        reopen_form=ReopenComplaintForm(),
        feedback_form=FeedbackForm(),
    )


@student_bp.post("/complaints/<int:complaint_id>/confirm")
@role_required("student")
def confirm(complaint_id: int):
    complaint = _get_owned_complaint(complaint_id)
    form = ConfirmRepairForm()
    if form.validate_on_submit():
        try:
            if complaint.status != "Resolved":
                flash(
                    f"Case {complaint.reference_code} is already '{complaint.status}'. "
                    "Reloaded current state.",
                    "info",
                )
                return redirect(url_for("student.complaint_detail", complaint_id=complaint.id))

            comment = (form.notes.data or "").strip()
            rating_raw = (form.rating.data or "").strip()
            complaint.status = "Closed"
            complaint.closed_at = utc_now()
            complaint.updated_at = utc_now()

            history_note = comment or "Student confirmed that the repair was successful."
            if rating_raw and complaint.feedback is None:
                rating_val = int(rating_raw)
                if 1 <= rating_val <= 5:
                    db.session.add(
                        Feedback(
                            complaint_id=complaint.id,
                            student_id=current_user.id,
                            rating=rating_val,
                            comment=comment,
                        )
                    )
                    history_note = f"Confirmed repair (Rating: {rating_val}/5). {comment}".strip()

            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action="Repair Confirmed & Closed",
                    from_status="Resolved",
                    to_status="Closed",
                    notes=history_note,
                )
            )
            notify_user(
                current_user.id,
                f"Case {complaint.reference_code} is now Closed.",
                complaint_id=complaint.id,
            )
            if complaint.assigned_staff_id:
                notify_user(
                    complaint.assigned_staff_id,
                    f"Student confirmed and closed {complaint.reference_code}.",
                    complaint_id=complaint.id,
                )
            db.session.commit()
            flash(f"Complaint {complaint.reference_code} confirmed and closed.", "success")
        except WorkflowError as exc:
            flash(str(exc), "danger")
    return redirect(url_for("student.complaint_detail", complaint_id=complaint.id))


@student_bp.route("/complaints/<int:complaint_id>/reopen", methods=["GET", "POST"])
@role_required("student")
def reopen(complaint_id: int):
    complaint = _get_owned_complaint(complaint_id)
    form = ReopenComplaintForm()
    if request.method == "GET":
        if complaint.status not in {"Resolved", "Closed"}:
            flash(
                f"Case {complaint.reference_code} cannot be reopened from '{complaint.status}'.",
                "info",
            )
            return redirect(url_for("student.complaint_detail", complaint_id=complaint.id))
        return render_template("student/reopen.html", complaint=complaint, form=form)

    if form.validate_on_submit():
        try:
            if complaint.status not in {"Resolved", "Closed"}:
                flash(
                    f"Case {complaint.reference_code} is currently '{complaint.status}'. "
                    "Reloaded current state.",
                    "info",
                )
                return redirect(url_for("student.complaint_detail", complaint_id=complaint.id))
            clean_reason = form.reason.data
            prev_status = complaint.status
            complaint.status = "Reopened"
            complaint.closed_at = None
            complaint.updated_at = utc_now()
            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action="Complaint Reopened",
                    from_status=prev_status,
                    to_status="Reopened",
                    notes=clean_reason,
                )
            )
            notify_user(
                current_user.id,
                f"Complaint {complaint.reference_code} has been reopened and returned to admin.",
                complaint_id=complaint.id,
            )
            notify_admins(
                f"Complaint {complaint.reference_code} was REOPENED by {current_user.name}: {clean_reason}",
                complaint_id=complaint.id,
            )
            if complaint.assigned_staff_id:
                notify_user(
                    complaint.assigned_staff_id,
                    f"Complaint {complaint.reference_code} was reopened by the student.",
                    complaint_id=complaint.id,
                )
            db.session.commit()
            flash(
                f"Complaint {complaint.reference_code} reopened with the same reference ID.",
                "warning",
            )
            return redirect(url_for("student.complaint_detail", complaint_id=complaint.id))
        except WorkflowError as exc:
            flash(str(exc), "danger")
    else:
        flash("Please provide a valid reason (5 to 500 characters) to reopen.", "danger")
    return render_template("student/reopen.html", complaint=complaint, form=form)


@student_bp.post("/complaints/<int:complaint_id>/feedback")
@role_required("student")
def feedback(complaint_id: int):
    complaint = _get_owned_complaint(complaint_id)
    form = FeedbackForm()
    if form.validate_on_submit():
        try:
            if complaint.status not in {"Resolved", "Closed"}:
                raise WorkflowError(
                    "Feedback can only be submitted once a repair is resolved or closed."
                )
            if complaint.feedback is not None:
                raise WorkflowError("Feedback has already been submitted for this complaint.")
            comment = (form.comment.data or "").strip()
            db.session.add(
                Feedback(
                    complaint_id=complaint.id,
                    student_id=current_user.id,
                    rating=form.rating.data,
                    comment=comment,
                )
            )
            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action="Feedback Submitted",
                    from_status=complaint.status,
                    to_status=complaint.status,
                    notes=f"Rating: {form.rating.data}/5. {comment}".strip(),
                )
            )
            db.session.commit()
            flash("Thank you! Your feedback has been recorded.", "success")
        except WorkflowError as exc:
            flash(str(exc), "danger")
    else:
        flash("Please select a valid rating.", "danger")
    return redirect(url_for("student.complaint_detail", complaint_id=complaint.id))
