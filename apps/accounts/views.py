from axes.utils import reset as axes_reset
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.services import model_diff, record

from .forms import ForcedPasswordChangeForm, LoginForm, ReasonForm, SetPasswordByAdminForm, UserForm
from .models import Role, User
from .permissions import require_cap


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


class LogoutView(auth_views.LogoutView):
    """POST only (Django default), so a link or image cannot sign someone out."""


@login_required
def password_change(request):
    forced = request.user.must_change_password
    form = ForcedPasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            user.must_change_password = False
            user.password_changed_at = timezone.now()
            user.save(update_fields=["must_change_password", "password_changed_at"])
            record(
                action="PASSWORD_CHANGE",
                module="accounts",
                user=user,
                object_type="user",
                object_id=user.pk,
                object_repr=user.username,
            )
        update_session_auth_hash(request, user)
        messages.success(request, "Your password has been changed.")
        return redirect("core:dashboard")
    return render(request, "accounts/password_change.html", {"form": form, "forced": forced})


# --- User administration (Super Admin) --------------------------------------


@require_cap("manage_users")
def user_list(request):
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "active")
    users = User.objects.all()
    if q:
        users = users.filter(Q(username__icontains=q) | Q(full_name__icontains=q))
    if status == "active":
        users = users.filter(is_active=True)
    elif status == "inactive":
        users = users.filter(is_active=False)
    page = Paginator(users.order_by("full_name"), 50).get_page(request.GET.get("page"))
    return render(request, "accounts/user_list.html", {"page": page, "q": q, "status": status})


@require_cap("manage_users")
def user_create(request):
    form = UserForm(request.POST or None, acting_user=request.user)
    pw_form = SetPasswordByAdminForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        pw_form.user = User(username=form.cleaned_data["username"], full_name=form.cleaned_data["full_name"])
        if pw_form.is_valid():
            with transaction.atomic():
                user = form.save(commit=False)
                user.set_password(pw_form.cleaned_data["password1"])
                user.must_change_password = True
                user.save()
                record(
                    action="USER_CREATE",
                    module="accounts",
                    user=request.user,
                    object_type="user",
                    object_id=user.pk,
                    object_repr=user.username,
                    after=user.audit_snapshot(),
                )
            messages.success(
                request, f"User “{user.username}” created. They must change the password at first sign-in."
            )
            return redirect("accounts:user_list")
    return render(request, "accounts/user_form.html", {"form": form, "pw_form": pw_form, "creating": True})


@require_cap("manage_users")
def user_edit(request, pk):
    user = get_object_or_404(User, pk=pk)
    before = user.audit_snapshot()
    form = UserForm(request.POST or None, instance=user, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            b, a = model_diff(before, user.audit_snapshot())
            if a:
                record(
                    action="USER_UPDATE",
                    module="accounts",
                    user=request.user,
                    object_type="user",
                    object_id=user.pk,
                    object_repr=user.username,
                    before=b,
                    after=a,
                )
        messages.success(request, "Changes saved.")
        return redirect("accounts:user_list")
    return render(request, "accounts/user_form.html", {"form": form, "creating": False, "target": user})


@require_cap("manage_users")
def user_set_password(request, pk):
    user = get_object_or_404(User, pk=pk)
    form = SetPasswordByAdminForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user.set_password(form.cleaned_data["password1"])
            user.must_change_password = True
            user.save(update_fields=["password", "must_change_password"])
            # A reset is how a locked-out user gets back in (UAT 10): lift the lockout too,
            # otherwise the new password would only work after the cool-off period.
            lock_cleared = axes_reset(username=user.username)
            record(
                action="USER_PASSWORD_RESET",
                module="accounts",
                user=request.user,
                object_type="user",
                object_id=user.pk,
                object_repr=user.username,
                after={"failed_attempts_cleared": lock_cleared},
            )
        note = " Their sign-in lock was lifted." if lock_cleared else ""
        messages.success(
            request, f"Temporary password set for “{user.username}”. They must change it at next sign-in.{note}"
        )
        return redirect("accounts:user_list")
    return render(request, "accounts/user_set_password.html", {"form": form, "target": user})


@require_cap("manage_users")
@require_POST
def user_toggle_active(request, pk):
    user = get_object_or_404(User, pk=pk)
    form = ReasonForm(request.POST)
    if not form.is_valid():
        messages.error(request, "A reason is required.")
        return redirect("accounts:user_edit", pk=pk)
    if user.pk == request.user.pk:
        messages.error(request, "You cannot deactivate your own account.")
        return redirect("accounts:user_edit", pk=pk)
    if (
        user.is_active
        and user.role == Role.SUPER_ADMIN
        and not User.objects.filter(role=Role.SUPER_ADMIN, is_active=True).exclude(pk=user.pk).exists()
    ):
        messages.error(request, "At least one active Super Administrator must remain.")
        return redirect("accounts:user_edit", pk=pk)
    with transaction.atomic():
        user.is_active = not user.is_active
        user.save(update_fields=["is_active"])
        record(
            action="USER_ACTIVATE" if user.is_active else "USER_DEACTIVATE",
            module="accounts",
            user=request.user,
            object_type="user",
            object_id=user.pk,
            object_repr=user.username,
            before={"is_active": not user.is_active},
            after={"is_active": user.is_active},
            reason=form.cleaned_data["reason"],
        )
    messages.success(request, f"User “{user.username}” {'activated' if user.is_active else 'deactivated'}.")
    return redirect("accounts:user_list")
