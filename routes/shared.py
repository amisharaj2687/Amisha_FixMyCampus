"""Shared routes: authentication, profile, notifications, and protected uploads."""

from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional

from models import Building, Category, Complaint, Notification, User, db
from routes import dashboard_endpoint_for

auth_bp = Blueprint("auth", __name__)
notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")
uploads_bp = Blueprint("uploads", __name__, url_prefix="/uploads")


def _strip(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) else value


class RegisterForm(FlaskForm):
    name = StringField(
        "Full name",
        filters=[_strip],
        validators=[DataRequired(), Length(min=2, max=120)],
    )
    email = StringField(
        "Email",
        filters=[_strip],
        validators=[DataRequired(), Email(), Length(max=150)],
    )
    department_or_specialty = StringField(
        "Department / Hostel",
        filters=[_strip],
        validators=[Optional(), Length(max=120)],
    )
    phone = StringField(
        "Phone Number",
        filters=[_strip],
        validators=[Optional(), Length(max=30)],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(),
            Length(min=8, max=128, message="Password must be at least 8 characters."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Create student account")


class LoginForm(FlaskForm):
    email = StringField("Email", filters=[_strip], validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Sign in")


class ProfileForm(FlaskForm):
    name = StringField("Full Name", validators=[DataRequired(), Length(min=2, max=120)])
    department_or_specialty = StringField(
        "Department / Specialty", validators=[Optional(), Length(max=120)]
    )
    phone = StringField("Phone Number", validators=[Optional(), Length(max=30)])
    submit = SubmitField("Update Profile")


class PasswordChangeForm(FlaskForm):
    current_password = PasswordField("Current Password", validators=[DataRequired()])
    new_password = PasswordField(
        "New Password", validators=[DataRequired(), Length(min=8, max=128)]
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[DataRequired(), EqualTo("new_password", message="Passwords must match.")],
    )
    submit = SubmitField("Change Password")


@auth_bp.get("/")
def home():
    if current_user.is_authenticated:
        return redirect(url_for(dashboard_endpoint_for(current_user.role)))
    total_cases = Complaint.query.count()
    resolved_cases = Complaint.query.filter(Complaint.status.in_(["Resolved", "Closed"])).count()
    active_staff = User.query.filter_by(role="staff", active=True).count()
    buildings_count = Building.query.count()
    categories_count = Category.query.filter_by(is_active=True).count()
    return render_template(
        "auth/home.html",
        login_form=LoginForm(),
        register_form=RegisterForm(),
        live_stats={
            "total": total_cases,
            "resolved": resolved_cases,
            "staff": active_staff,
            "buildings": buildings_count,
            "categories": categories_count,
        },
    )


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for(dashboard_endpoint_for(current_user.role)))

    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first():
            flash("An account with that email already exists.", "danger")
            return render_template("auth/register.html", form=form)

        user = User(
            name=form.name.data.strip(),
            email=email,
            role="student",
            department_or_specialty=(form.department_or_specialty.data or "").strip() or None,
            phone=(form.phone.data or "").strip() or None,
            active=True,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("Account created successfully. Please sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for(dashboard_endpoint_for(current_user.role)))

    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email).first()
        if user is None or not user.check_password(form.password.data):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html", form=form)
        if not user.is_active:
            flash("Your account is deactivated. Contact campus administration.", "danger")
            return render_template("auth/login.html", form=form)

        login_user(user)
        flash(f"Welcome back, {user.name}!", "success")
        return redirect(url_for(dashboard_endpoint_for(user.role)))

    return render_template("auth/login.html", form=form)


@auth_bp.post("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if not current_user.is_active:
        logout_user()
        return redirect(url_for("auth.login"))

    profile_form = ProfileForm(obj=current_user)
    password_form = PasswordChangeForm()

    if "submit" in profile_form.data and profile_form.validate_on_submit():
        current_user.name = profile_form.name.data.strip()
        current_user.department_or_specialty = (
            profile_form.department_or_specialty.data or ""
        ).strip() or None
        current_user.phone = (profile_form.phone.data or "").strip() or None
        db.session.commit()
        flash("Profile updated successfully.", "success")
        return redirect(url_for("auth.profile"))

    return render_template(
        "auth/profile.html",
        profile_form=profile_form,
        password_form=password_form,
    )


@auth_bp.post("/profile/password")
@login_required
def change_password():
    profile_form = ProfileForm(obj=current_user)
    password_form = PasswordChangeForm()

    if password_form.validate_on_submit():
        if not current_user.check_password(password_form.current_password.data):
            flash("Current password is incorrect.", "danger")
            return render_template(
                "auth/profile.html",
                profile_form=profile_form,
                password_form=password_form,
            )
        current_user.set_password(password_form.new_password.data)
        db.session.commit()
        flash("Password changed successfully.", "success")
        return redirect(url_for("auth.profile"))

    return render_template(
        "auth/profile.html",
        profile_form=profile_form,
        password_form=password_form,
    )


@notifications_bp.get("/")
@login_required
def list_notifications():
    items = (
        Notification.query.filter_by(user_id=current_user.id)
        .order_by(Notification.is_read.asc(), Notification.created_at.desc(), Notification.id.desc())
        .all()
    )
    enriched: list[dict[str, object]] = []
    for n in items:
        link_url = None
        link_label = "View activity"
        if n.complaint is not None:
            if current_user.role == "student" and n.complaint.student_id == current_user.id:
                link_url = url_for("student.complaint_detail", complaint_id=n.complaint.id)
                if n.complaint.status == "Resolved":
                    link_label = "Review repair"
            elif current_user.role == "admin":
                link_url = url_for("admin.complaint_detail", complaint_id=n.complaint.id)
            elif (
                current_user.role == "staff"
                and n.complaint.assigned_staff_id == current_user.id
            ):
                link_url = url_for("staff.complaint_detail", complaint_id=n.complaint.id)
        enriched.append({"notif": n, "link_url": link_url, "link_label": link_label})
    return render_template("notifications/index.html", notifications=enriched)


@notifications_bp.post("/<int:notif_id>/read")
@login_required
def mark_read(notif_id: int):
    notif = Notification.query.filter_by(id=notif_id, user_id=current_user.id).first_or_404()
    notif.is_read = True
    db.session.commit()
    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.post("/read-all")
@login_required
def mark_all_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    flash("All notifications marked as read.", "info")
    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.get("/back")
@login_required
def back_to_dashboard():
    return redirect(url_for(dashboard_endpoint_for(current_user.role)))


@uploads_bp.get("/<int:complaint_id>/<path:filename>")
@login_required
def get_uploaded_photo(complaint_id: int, filename: str):
    """Serve private complaint/completion photos only to authorized users."""
    complaint = db.get_or_404(Complaint, complaint_id)

    allowed = False
    if current_user.role == "admin":
        allowed = True
    elif current_user.role == "student" and complaint.student_id == current_user.id:
        allowed = True
    elif current_user.role == "staff" and complaint.assigned_staff_id == current_user.id:
        allowed = True

    if not allowed:
        abort(403)

    valid_files = {
        f
        for f in [
            complaint.photo_filename,
            complaint.completion_photo_filename,
            *(h.photo_filename for h in complaint.history),
        ]
        if f
    }
    if filename not in valid_files:
        abort(404)

    return send_from_directory(current_app.config["UPLOAD_FOLDER"], filename)

