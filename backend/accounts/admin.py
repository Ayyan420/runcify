from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from accounts.models import SSHPublicKey, User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    ordering = ["email"]
    list_display = ["email", "is_staff", "is_active", "email_verified_at", "created_at"]
    search_fields = ["email"]
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Status", {"fields": ("email_verified_at", "is_active", "is_staff", "is_superuser")}),
        ("Permissions", {"fields": ("groups", "user_permissions")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),
    )


@admin.register(SSHPublicKey)
class SSHPublicKeyAdmin(admin.ModelAdmin):
    list_display = ["user", "label", "fingerprint", "created_at", "last_used_at"]
    search_fields = ["user__email", "label", "fingerprint"]
    readonly_fields = ["fingerprint", "created_at", "last_used_at"]
