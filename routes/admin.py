"""Admin views: queue, triage, worker matching & assignment, people, categories, reports & CSV."""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf import FlaskForm
from wtforms import PasswordField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, Length, Optional

from models import ActivityHistory, Building, Category, Complaint, User, db, utc_now
from routes import WorkflowError, notify_user, role_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")
reports_bp = Blueprint("reports", __name__, url_prefix="/admin/reports")

PRIORITY_CHOICES = [
    ("Critical", "Critical"),
    ("High", "High"),
    ("Medium", "Medium"),
    ("Low", "Low"),
]
PRIORITY_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
UNRESOLVED_STATUSES = {"Pending", "Reopened", "Assigned", "In progress"}


class TriageForm(FlaskForm):
    priority = SelectField("Priority", choices=PRIORITY_CHOICES, validators=[DataRequired()])
    category_id = SelectField("Category", coerce=int, validators=[DataRequired()])
    submit = SubmitField("Update Priority & Category")


class AssignWorkerForm(FlaskForm):
    category_id = SelectField(
        "Category", coerce=int, validators=[Optional()], validate_choice=False
    )
    priority = SelectField(
        "Priority", choices=PRIORITY_CHOICES, validators=[Optional()], validate_choice=False
    )
    staff_id = SelectField("Available worker", coerce=int, validators=[DataRequired()])
    reason = TextAreaField(
        "Assignment note",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Assign and notify")


def _strip(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) else value


class CreateUserForm(FlaskForm):
    name = StringField("Full Name", filters=[_strip], validators=[DataRequired(), Length(min=2, max=120)])
    email = StringField("Email", filters=[_strip], validators=[DataRequired(), Email(), Length(max=150)])
    role = SelectField(
        "Role",
        choices=[("staff", "Maintenance"), ("admin", "Administrator"), ("student", "Student")],
        default="staff",
        validators=[DataRequired()],
    )
    department_or_specialty = StringField(
        "Service Category / Department", filters=[_strip], validators=[Optional(), Length(max=120)]
    )
    phone = StringField("Phone", filters=[_strip], validators=[Optional(), Length(max=30)])
    password = PasswordField("Initial Password", validators=[DataRequired(), Length(min=8, max=128)])
    submit = SubmitField("Create Account")


class EditUserForm(FlaskForm):
    name = StringField("Full Name", filters=[_strip], validators=[DataRequired(), Length(min=2, max=120)])
    department_or_specialty = StringField(
        "Service Category / Department", filters=[_strip], validators=[Optional(), Length(max=120)]
    )
    submit = SubmitField("Save Changes")


class CategoryForm(FlaskForm):
    name = StringField("New category", filters=[_strip], validators=[DataRequired(), Length(min=2, max=80)])
    description = StringField("Description", filters=[_strip], validators=[Optional(), Length(max=255)])
    submit = SubmitField("Add category")


class RenameCategoryForm(FlaskForm):
    name = StringField("Category name", filters=[_strip], validators=[DataRequired(), Length(min=2, max=80)])
    submit = SubmitField("Rename")


@dataclass(frozen=True)
class StaffWorkload:
    staff: User
    active_count: int


@dataclass
class ReportSummary:
    complaints: list[Complaint]
    total_count: int
    open_count: int
    awaiting_review_count: int
    closed_count: int
    reopened_count: int
    resolved_or_closed_count: int
    resolution_rate_pct: float
    avg_resolution_hours: float | None
    total_resolution_hours: float
    resolved_duration_count: int
    category_breakdown: list[tuple[str, int, int]]


def _staff_matches_category(staff: User, category: Category | None) -> bool:
    if category is None:
        return True
    specialty = (staff.department_or_specialty or "").strip().lower()
    if not specialty:
        return False
    if specialty == category.name.strip().lower():
        return True
    cat_tokens = [t for t in re.findall(r"[a-z0-9]+", category.name.lower()) if len(t) >= 2]
    return any(tok in specialty for tok in cat_tokens)


def get_staff_workloads(category: Category | None = None) -> list[StaffWorkload]:
    staff_users = User.query.filter_by(role="staff", active=True).all()
    if category is not None:
        staff_users = [s for s in staff_users if _staff_matches_category(s, category)]
    workloads = [
        StaffWorkload(
            staff=s,
            active_count=Complaint.query.filter(
                Complaint.assigned_staff_id == s.id,
                Complaint.status.in_(["Assigned", "In progress"]),
            ).count(),
        )
        for s in staff_users
    ]
    workloads.sort(key=lambda item: (item.active_count, item.staff.name.lower()))
    return workloads


def suggest_lowest_workload_staff(category: Category | None = None) -> StaffWorkload | None:
    workloads = get_staff_workloads(category=category)
    return workloads[0] if workloads else None


def _generate_report_summary(
    *,
    date_from: str = "",
    date_to: str = "",
    category_id: int | None = None,
    status: str = "",
) -> ReportSummary:
    query = Complaint.query
    if date_from:
        query = query.filter(Complaint.created_at >= datetime.strptime(date_from, "%Y-%m-%d"))
    if date_to:
        dt_to = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
        query = query.filter(Complaint.created_at < dt_to)
    if category_id:
        query = query.filter_by(category_id=category_id)
    if status:
        query = query.filter_by(status=status)

    complaints = query.order_by(Complaint.created_at.desc(), Complaint.id.desc()).all()
    total = len(complaints)
    resolved_or_closed = sum(1 for c in complaints if c.status in {"Resolved", "Closed"})
    durations = [
        max(0.0, (c.resolved_at - c.created_at).total_seconds() / 3600.0)
        for c in complaints
        if c.status in {"Resolved", "Closed"} and c.resolved_at and c.created_at
    ]

    counts_by_cat: dict[str, int] = {}
    for c in complaints:
        cname = c.category.name if c.category else "Unknown"
        counts_by_cat[cname] = counts_by_cat.get(cname, 0) + 1
    max_cat = max(counts_by_cat.values()) if counts_by_cat else 1
    breakdown = [
        (name, cnt, max(4, round((cnt / max_cat) * 100)))
        for name, cnt in sorted(counts_by_cat.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return ReportSummary(
        complaints=complaints,
        total_count=total,
        open_count=sum(
            1 for c in complaints if c.status in {"Pending", "Assigned", "In progress", "Reopened"}
        ),
        awaiting_review_count=sum(1 for c in complaints if c.status == "Resolved"),
        closed_count=sum(1 for c in complaints if c.status == "Closed"),
        reopened_count=sum(1 for c in complaints if c.status == "Reopened"),
        resolved_or_closed_count=resolved_or_closed,
        resolution_rate_pct=round((resolved_or_closed / total) * 100, 1) if total else 0.0,
        avg_resolution_hours=round(sum(durations) / len(durations), 1) if durations else None,
        total_resolution_hours=round(sum(durations), 1),
        resolved_duration_count=len(durations),
        category_breakdown=breakdown,
    )


@admin_bp.get("/dashboard")
@role_required("admin")
def dashboard():
    q = (request.args.get("q") or "").strip()
    status_filter = (request.args.get("status") or "").strip()
    priority_filter = (request.args.get("priority") or "").strip()
    category_id = request.args.get("category_id", type=int)
    staff_id = request.args.get("staff_id", type=int)
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    quick = (request.args.get("quick") or "").strip()
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = max(1, min(50, request.args.get("per_page", default=10, type=int)))

    query = Complaint.query.join(Building, Complaint.building_id == Building.id)
    if q:
        like_term = f"%{q}%"
        query = query.filter(
            (Complaint.reference_code.ilike(like_term))
            | (Complaint.title.ilike(like_term))
            | (Complaint.location_detail.ilike(like_term))
            | (Building.name.ilike(like_term))
        )
    if quick == "needs_action":
        query = query.filter(Complaint.status.in_(["Pending", "Reopened"]))
    elif status_filter:
        query = query.filter(Complaint.status == status_filter)
    if priority_filter:
        query = query.filter(Complaint.priority == priority_filter)
    if category_id:
        query = query.filter(Complaint.category_id == category_id)
    if staff_id:
        query = query.filter(Complaint.assigned_staff_id == staff_id)
    if date_from:
        query = query.filter(Complaint.created_at >= datetime.strptime(date_from, "%Y-%m-%d"))
    if date_to:
        dt_to = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
        query = query.filter(Complaint.created_at < dt_to)

    filtered = query.all()

    # Queue order: Critical -> High -> Medium -> Low; unresolved oldest first; resolved/closed after
    filtered.sort(
        key=lambda c: (
            0 if c.status in UNRESOLVED_STATUSES else 1,
            PRIORITY_RANK.get(c.priority, 2),
            c.created_at,
            c.id,
        )
    )

    total_filtered = len(filtered)
    open_count = sum(1 for c in filtered if c.status in UNRESOLVED_STATUSES)
    awaiting_review_count = sum(1 for c in filtered if c.status == "Resolved")
    closed_count = sum(1 for c in filtered if c.status == "Closed")

    stats = {
        "open": open_count,
        "awaiting_review": awaiting_review_count,
        "closed": closed_count,
        "total": open_count + awaiting_review_count + closed_count,
        "pending": sum(1 for c in filtered if c.status == "Pending"),
        "reopened": sum(1 for c in filtered if c.status == "Reopened"),
        "assigned": sum(1 for c in filtered if c.status == "Assigned"),
        "in_progress": sum(1 for c in filtered if c.status == "In progress"),
        "resolved": awaiting_review_count,
    }

    total_pages = max(1, math.ceil(total_filtered / per_page))
    page = min(page, total_pages)
    start_idx = (page - 1) * per_page
    end_idx = start_idx + per_page
    page_complaints = filtered[start_idx:end_idx]

    return render_template(
        "admin/dashboard.html",
        complaints=page_complaints,
        stats=stats,
        workloads=get_staff_workloads(),
        categories=Category.query.order_by(Category.name.asc()).all(),
        staff_members=User.query.filter_by(role="staff", active=True).order_by(User.name.asc()).all(),
        filters={
            "q": q,
            "status": status_filter,
            "priority": priority_filter,
            "category_id": category_id,
            "staff_id": staff_id,
            "date_from": date_from,
            "date_to": date_to,
            "quick": quick,
        },
        pagination={
            "page": page,
            "per_page": per_page,
            "total": total_filtered,
            "total_pages": total_pages,
            "start": start_idx + 1 if total_filtered > 0 else 0,
            "end": min(end_idx, total_filtered),
        },
    )


@admin_bp.get("/complaints/<int:complaint_id>")
@role_required("admin")
def complaint_detail(complaint_id: int):
    complaint = db.get_or_404(Complaint, complaint_id)
    categories = Category.query.filter_by(is_active=True).order_by(Category.name.asc()).all()
    matching_workloads = get_staff_workloads(category=complaint.category)
    suggested = suggest_lowest_workload_staff(category=complaint.category)

    triage_form = TriageForm(priority=complaint.priority, category_id=complaint.category_id)
    triage_form.category_id.choices = [(c.id, c.name) for c in categories]

    assign_form = AssignWorkerForm(
        category_id=complaint.category_id,
        priority=complaint.priority,
    )
    assign_form.category_id.choices = [(c.id, c.name) for c in categories]
    assign_form.staff_id.choices = [
        (
            w.staff.id,
            f"{w.staff.name} / {w.staff.department_or_specialty or 'General'} / {w.active_count} active jobs",
        )
        for w in matching_workloads
    ]
    if complaint.assigned_staff_id and any(
        w.staff.id == complaint.assigned_staff_id for w in matching_workloads
    ):
        assign_form.staff_id.data = complaint.assigned_staff_id
    elif suggested:
        assign_form.staff_id.data = suggested.staff.id

    return render_template(
        "admin/complaint_detail.html",
        complaint=complaint,
        triage_form=triage_form,
        assign_form=assign_form,
        workloads=matching_workloads,
        suggested=suggested,
    )


@admin_bp.post("/complaints/<int:complaint_id>/triage")
@role_required("admin")
def triage_complaint(complaint_id: int):
    complaint = db.get_or_404(Complaint, complaint_id)
    categories = Category.query.filter_by(is_active=True).order_by(Category.name.asc()).all()
    form = TriageForm()
    form.category_id.choices = [(c.id, c.name) for c in categories]

    if form.validate_on_submit():
        try:
            cat = db.session.get(Category, form.category_id.data)
            if cat is None or not cat.is_active:
                raise WorkflowError("Selected category is invalid or inactive.")
            changes: list[str] = []
            if complaint.priority != form.priority.data:
                changes.append(f"Priority: {complaint.priority} -> {form.priority.data}")
                complaint.priority = form.priority.data
            if complaint.category_id != form.category_id.data:
                old_name = complaint.category.name if complaint.category else str(complaint.category_id)
                changes.append(f"Category: {old_name} -> {cat.name}")
                complaint.category_id = form.category_id.data
                if (
                    complaint.assigned_staff is not None
                    and not _staff_matches_category(complaint.assigned_staff, cat)
                    and complaint.status in {"Assigned", "In progress"}
                ):
                    old_staff = complaint.assigned_staff
                    complaint.assigned_staff_id = None
                    complaint.status = "Pending"
                    changes.append(
                        f"Worker {old_staff.name} (ID {old_staff.id}) removed; reassignment required for {cat.name}"
                    )
                    notify_user(
                        old_staff.id,
                        f"Complaint {complaint.reference_code} moved to {cat.name} and left your queue.",
                        complaint_id=complaint.id,
                    )
            if not changes:
                raise WorkflowError("No priority or category changes detected.")
            complaint.updated_at = utc_now()
            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action="Triage Updated",
                    from_status=complaint.status,
                    to_status=complaint.status,
                    notes="; ".join(changes),
                )
            )
            db.session.commit()
            flash("Priority/category updated.", "success")
        except WorkflowError as exc:
            flash(str(exc), "warning")
    else:
        flash("Invalid triage form input.", "danger")
    return redirect(url_for("admin.complaint_detail", complaint_id=complaint.id))


@admin_bp.post("/complaints/<int:complaint_id>/assign")
@role_required("admin")
def assign_complaint(complaint_id: int):
    complaint = db.get_or_404(Complaint, complaint_id)
    categories = Category.query.filter_by(is_active=True).order_by(Category.name.asc()).all()
    all_active_staff = User.query.filter_by(role="staff", active=True).all()

    form = AssignWorkerForm()
    form.category_id.choices = [(c.id, c.name) for c in categories]
    form.staff_id.choices = [(s.id, s.name) for s in all_active_staff]

    if form.validate_on_submit():
        target_category = (
            db.session.get(Category, form.category_id.data)
            if form.category_id.data
            else complaint.category
        )
        target_priority = form.priority.data or complaint.priority
        staff_user = db.session.get(User, form.staff_id.data)

        try:
            if target_category is None or not target_category.is_active:
                raise WorkflowError("Selected category is invalid or inactive.")
            if staff_user is None or staff_user.role != "staff" or not staff_user.is_active:
                raise WorkflowError("Selected maintenance worker is invalid or inactive.")
            if not _staff_matches_category(staff_user, target_category):
                raise WorkflowError(
                    f"Worker {staff_user.name} does not match the '{target_category.name}' category. "
                    "Activate or add a qualified worker first."
                )
            if complaint.status in {"Resolved", "Closed"}:
                raise WorkflowError(
                    f"Cannot assign worker when complaint status is '{complaint.status}'."
                )

            # Apply category/priority updates if submitted together, keeping original description intact
            triage_notes: list[str] = []
            if complaint.priority != target_priority:
                triage_notes.append(f"Priority: {complaint.priority} -> {target_priority}")
                complaint.priority = target_priority
            if complaint.category_id != target_category.id:
                old_cat = complaint.category.name if complaint.category else ""
                triage_notes.append(f"Category: {old_cat} -> {target_category.name}")
                complaint.category_id = target_category.id

            prev_status = complaint.status
            reason = (form.reason.data or "").strip()
            is_reassignment = complaint.assigned_staff_id is not None and prev_status in {
                "Assigned",
                "In progress",
            }
            if is_reassignment:
                if complaint.assigned_staff_id == staff_user.id:
                    raise WorkflowError("Complaint is already assigned to this maintenance worker.")
                if not reason:
                    raise WorkflowError(
                        "A reassignment reason is required when reassigning a complaint."
                    )
                old_staff = complaint.assigned_staff
                old_id = old_staff.id if old_staff else 0
                old_name = old_staff.name if old_staff else "previous worker"
                action = "Complaint Reassigned"
                note = (
                    f"Reassigned from {old_name} (ID {old_id}) to {staff_user.name} (ID {staff_user.id}). "
                    f"Reason: {reason}"
                )
                if old_staff:
                    notify_user(
                        old_staff.id,
                        f"Complaint {complaint.reference_code} was reassigned to {staff_user.name}.",
                        complaint_id=complaint.id,
                    )
            else:
                action = "Worker Assigned"
                note = f"Assigned to {staff_user.name} (ID {staff_user.id})."
                if reason:
                    note = f"{note} Note: {reason}"

            if triage_notes:
                note = f"{'; '.join(triage_notes)}. {note}"

            complaint.assigned_staff_id = staff_user.id
            complaint.status = "Assigned"
            complaint.updated_at = utc_now()
            db.session.add(
                ActivityHistory(
                    complaint_id=complaint.id,
                    actor_id=current_user.id,
                    action=action,
                    from_status=prev_status,
                    to_status="Assigned",
                    notes=note,
                )
            )
            notify_user(
                staff_user.id,
                f"You have been assigned complaint {complaint.reference_code}: {complaint.title}.",
                complaint_id=complaint.id,
            )
            notify_user(
                complaint.student_id,
                f"Your complaint {complaint.reference_code} has been assigned to {staff_user.name}.",
                complaint_id=complaint.id,
            )
            db.session.commit()
            flash(f"Complaint {complaint.reference_code} assigned to {staff_user.name}.", "success")
        except WorkflowError as exc:
            flash(str(exc), "danger")
    else:
        flash("Please select a valid maintenance worker.", "danger")
    return redirect(url_for("admin.complaint_detail", complaint_id=complaint.id))


def _worker_active_jobs_count(user_id: int) -> int:
    return Complaint.query.filter(
        Complaint.assigned_staff_id == user_id,
        Complaint.status.in_(["Assigned", "In progress"]),
    ).count()


@admin_bp.route("/users", methods=["GET", "POST"])
@role_required("admin")
def manage_users():
    form = CreateUserForm()
    active_categories = Category.query.filter_by(is_active=True).order_by(Category.name.asc()).all()
    if form.validate_on_submit():
        email = form.email.data.lower()
        if User.query.filter_by(email=email).first():
            flash("A user with this email already exists.", "danger")
        elif form.role.data == "staff" and not (form.department_or_specialty.data or "").strip():
            flash("Please select a service category for the maintenance staff account.", "danger")
        else:
            user = User(
                name=form.name.data,
                email=email,
                role=form.role.data,
                department_or_specialty=(form.department_or_specialty.data or "").strip() or None,
                phone=(form.phone.data or "").strip() or None,
                active=True,
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            flash(f"Created {user.role} account for {user.name}.", "success")
            return redirect(url_for("admin.manage_users"))

    users = User.query.order_by(User.role.asc(), User.name.asc()).all()
    return render_template(
        "admin/users.html",
        users=users,
        form=form,
        categories=Category.query.order_by(Category.name.asc()).all(),
        active_categories=active_categories,
        cat_form=CategoryForm(),
    )


@admin_bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_user(user_id: int):
    user = db.get_or_404(User, user_id)
    form = EditUserForm(obj=user)
    active_categories = Category.query.filter_by(is_active=True).order_by(Category.name.asc()).all()

    if form.validate_on_submit():
        new_specialty = (form.department_or_specialty.data or "").strip() or None
        if (
            user.role == "staff"
            and new_specialty != user.department_or_specialty
            and _worker_active_jobs_count(user.id) > 0
        ):
            flash(
                "Transfer all Assigned and In progress jobs before changing this worker's category.",
                "danger",
            )
            return render_template(
                "admin/edit_user.html",
                user=user,
                form=form,
                active_categories=active_categories,
            )

        user.name = form.name.data
        user.department_or_specialty = new_specialty
        db.session.commit()
        flash(f"Updated account for {user.name}.", "success")
        return redirect(url_for("admin.manage_users"))

    return render_template(
        "admin/edit_user.html",
        user=user,
        form=form,
        active_categories=active_categories,
    )


@admin_bp.post("/users/<int:user_id>/toggle")
@role_required("admin")
def toggle_user(user_id: int):
    user = db.get_or_404(User, user_id)
    if user.active:
        if user.id == current_user.id:
            flash("You cannot deactivate your own currently signed-in admin account.", "danger")
            return redirect(url_for("admin.manage_users"))
        if user.role == "admin":
            active_admins = User.query.filter_by(role="admin", active=True).count()
            if active_admins <= 1:
                flash("Cannot disable the last active administrator.", "danger")
                return redirect(url_for("admin.manage_users"))
        if user.role == "staff" and _worker_active_jobs_count(user.id) > 0:
            flash(
                "Transfer all Assigned and In progress jobs before disabling this worker.",
                "danger",
            )
            return redirect(url_for("admin.manage_users"))

    user.active = not user.active
    db.session.commit()
    state = "activated" if user.active else "deactivated"
    flash(f"Account for {user.name} has been {state}.", "info")
    return redirect(url_for("admin.manage_users"))


@admin_bp.route("/categories", methods=["GET", "POST"])
@role_required("admin")
def manage_categories():
    form = CategoryForm()
    if form.validate_on_submit():
        name = form.name.data
        if not name:
            flash("Category name cannot be blank.", "danger")
        elif Category.query.filter(Category.name.ilike(name)).first():
            flash("A category with that name already exists.", "danger")
        else:
            cat = Category(
                name=name,
                description=(form.description.data or "").strip() or None,
                is_active=True,
            )
            db.session.add(cat)
            db.session.commit()
            flash(f"Category '{cat.name}' added.", "success")
            return redirect(url_for("admin.manage_categories"))
    elif request.method == "POST":
        flash("Please provide a valid category name (2–80 characters).", "danger")

    categories = Category.query.order_by(Category.name.asc()).all()
    return render_template(
        "admin/categories.html",
        categories=categories,
        form=form,
        rename_form=RenameCategoryForm(),
    )


@admin_bp.post("/categories/<int:category_id>/rename")
@role_required("admin")
def rename_category(category_id: int):
    cat = db.get_or_404(Category, category_id)
    form = RenameCategoryForm()
    if form.validate_on_submit():
        new_name = form.name.data
        existing = Category.query.filter(Category.name.ilike(new_name), Category.id != cat.id).first()
        if existing:
            flash("Another category with that name already exists.", "danger")
        else:
            cat.name = new_name
            db.session.commit()
            flash(f"Category renamed to '{cat.name}'.", "success")
    else:
        flash("Category name cannot be blank.", "danger")
    return redirect(url_for("admin.manage_categories"))


@admin_bp.post("/categories/<int:category_id>/toggle")
@role_required("admin")
def toggle_category(category_id: int):
    cat = db.get_or_404(Category, category_id)
    cat.is_active = not cat.is_active
    db.session.commit()
    state = "activated" if cat.is_active else "retired"
    flash(f"Category '{cat.name}' {state}.", "info")
    return redirect(url_for("admin.manage_categories"))


@reports_bp.get("/")
@role_required("admin")
def index():
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    category_id = request.args.get("category_id", type=int)
    status = (request.args.get("status") or "").strip()

    summary = _generate_report_summary(
        date_from=date_from,
        date_to=date_to,
        category_id=category_id,
        status=status,
    )
    categories = Category.query.order_by(Category.name.asc()).all()

    return render_template(
        "admin/reports.html",
        summary=summary,
        categories=categories,
        filters={
            "date_from": date_from,
            "date_to": date_to,
            "category_id": category_id,
            "status": status,
        },
    )


@reports_bp.get("/export.csv")
@role_required("admin")
def export_csv():
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    category_id = request.args.get("category_id", type=int)
    status = (request.args.get("status") or "").strip()

    summary = _generate_report_summary(
        date_from=date_from,
        date_to=date_to,
        category_id=category_id,
        status=status,
    )
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Category",
            "Building",
            "Priority",
            "Status",
            "Created At",
            "Latest Resolution At",
        ]
    )
    for c in summary.complaints:
        writer.writerow(
            [
                c.reference_code,
                c.category.name if c.category else "",
                c.building.name if c.building else "",
                c.priority,
                c.status,
                c.created_at.strftime("%Y-%m-%d %H:%M") if c.created_at else "",
                c.resolved_at.strftime("%Y-%m-%d %H:%M") if c.resolved_at else "",
            ]
        )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=fixmycampus_report.csv"},
    )
