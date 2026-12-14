from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.core.validators import RegexValidator

from .models import Role, User
from .permissions import FLAGS_BY_ROLE

FLAG_FIELDS = ("perm_approver", "perm_view_costs", "perm_import", "perm_request_reversal")


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        max_length=150, widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username"})
    )
    error_messages = {
        "invalid_login": (
            "Incorrect username or password. After %(limit)s failed attempts the account is locked for a while."
        ),
        "inactive": "This account is deactivated. Contact the Super Administrator.",
    }

    def get_invalid_login_error(self):
        from django.conf import settings

        return forms.ValidationError(
            self.error_messages["invalid_login"] % {"limit": settings.AXES_FAILURE_LIMIT},
            code="invalid_login",
        )


class ForcedPasswordChangeForm(PasswordChangeForm):
    def clean(self):
        cleaned = super().clean()
        old, new = cleaned.get("old_password"), cleaned.get("new_password1")
        if old and new and old == new:
            raise forms.ValidationError("The new password must be different from the current one.")
        return cleaned


class UserForm(forms.ModelForm):
    """Create/edit a user (Super Admin only). Passwords are set separately."""

    class Meta:
        model = User
        fields = ("username", "full_name", "email", "role", *FLAG_FIELDS)
        help_texts = {
            "username": "Lower-case letters, digits and . _ - only. Used to sign in.",
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        self.fields["email"].required = False
        self.fields["username"].validators.append(
            RegexValidator(r"^[a-zA-Z0-9._-]{3,50}$", "Use 3–50 letters, digits, dots, dashes or underscores.")
        )

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lower()
        clash = User.objects.filter(username__iexact=username)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        allowed = FLAGS_BY_ROLE.get(role, set())
        for flag in FLAG_FIELDS:
            if cleaned.get(flag) and flag not in allowed:
                # Silently clearing could hide a mistake; tell the admin instead.
                self.add_error(flag, f"Not available for the role “{Role(role).label}”.")
        # Protect against locking everybody out of administration.
        if self.instance.pk and self.instance.role == Role.SUPER_ADMIN and role != Role.SUPER_ADMIN:
            if self.acting_user and self.instance.pk == self.acting_user.pk:
                raise forms.ValidationError("You cannot remove your own Super Administrator role.")
            if not User.objects.filter(role=Role.SUPER_ADMIN, is_active=True).exclude(pk=self.instance.pk).exists():
                raise forms.ValidationError("At least one active Super Administrator must remain.")
        return cleaned


class SetPasswordByAdminForm(forms.Form):
    password1 = forms.CharField(
        label="Temporary password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"})
    )
    password2 = forms.CharField(
        label="Repeat temporary password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"})
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError("The two passwords do not match.")
        if p1:
            password_validation.validate_password(p1, self.user)
        return cleaned


class ReasonForm(forms.Form):
    reason = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2}), max_length=500, help_text="Recorded in the audit log."
    )
