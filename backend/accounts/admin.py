from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import path, reverse

from accounts.impersonation import create_impersonation_code
from accounts.models import SSHPublicKey, User
from audit.models import record
from core.admin_widgets import admin_button


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    ordering = ["email"]
    list_display = ["email", "is_staff", "is_active", "email_verified_at", "created_at", "impersonate_link"]
    search_fields = ["email"]
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Status", {"fields": ("email_verified_at", "is_active", "is_staff", "is_superuser")}),
        ("Permissions", {"fields": ("groups", "user_permissions")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),
    )

    @admin.display(description="Login as")
    def impersonate_link(self, obj):
        # Never offer this for staff/superuser rows -- see
        # impersonate_view's own hard check for why, kept here too so the
        # button doesn't even appear where it would just 403.
        if obj.is_staff or obj.is_superuser or not obj.is_active:
            return "—"
        url = reverse("admin:accounts_user_impersonate", args=[obj.pk])
        return admin_button(url, "Login as", icon="login", variant="secondary")

    def get_urls(self):
        return [
            path(
                "<path:object_id>/impersonate/",
                self.admin_site.admin_view(self.impersonate_view),
                name="accounts_user_impersonate",
            ),
        ] + super().get_urls()

    def impersonate_view(self, request, object_id):
        # docs/dev/*: only a real superuser may impersonate a customer,
        # and never another staff member/superuser -- this is a genuinely
        # dangerous capability (full account access, no password check),
        # so the check lives here in the view, not just in the button's
        # visibility, since the URL is reachable directly regardless of
        # what impersonate_link() chose to render.
        if not request.user.is_superuser:
            messages.error(request, "Only a superuser can log in as another user.")
            return HttpResponseRedirect(reverse("admin:accounts_user_changelist"))

        target = get_object_or_404(User, pk=object_id)
        if target.is_staff or target.is_superuser:
            messages.error(request, "Staff and superuser accounts cannot be impersonated.")
            return HttpResponseRedirect(reverse("admin:accounts_user_changelist"))
        if not target.is_active:
            messages.error(request, "This account is inactive and cannot be impersonated.")
            return HttpResponseRedirect(reverse("admin:accounts_user_changelist"))

        code = create_impersonation_code(target.pk)
        record("user.impersonation_started", target, actor=request.user)
        return HttpResponseRedirect(f"{settings.FRONTEND_URL}/impersonate/{code}")


@admin.register(SSHPublicKey)
class SSHPublicKeyAdmin(admin.ModelAdmin):
    list_display = ["user", "label", "fingerprint", "created_at", "last_used_at"]
    search_fields = ["user__email", "label", "fingerprint"]
    readonly_fields = ["fingerprint", "created_at", "last_used_at"]
