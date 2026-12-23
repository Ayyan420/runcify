import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from encrypted_model_fields.fields import EncryptedCharField


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("Users must have an email address")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        # Superusers are Ops Panel staff, not customer accounts -- see
        # docs/dev/08-security-model.md ("staff accounts live outside the
        # customer Workspace model entirely").
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("email_verified_at", None)
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """docs/dev/03-data-model.md: User entity. Email is the login identifier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    first_name = models.CharField(max_length=60, blank=True)
    last_name = models.CharField(max_length=60, blank=True)
    # A 128 px square, re-encoded by us (accounts/avatars.py), so a few KB: no file storage, and nothing of the uploaded file is kept.
    avatar = models.BinaryField(null=True, blank=True, editable=False)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    def __str__(self):
        return self.email

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def email_verified(self):
        return self.email_verified_at is not None


class SSHPublicKey(models.Model):
    """
    docs/dev/19-restricted-shell.md: the real SSH front door authenticates
    against these, the same way GitHub/GitLab account SSH keys work. One
    user can register several (laptop, CI box, ...).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ssh_keys")
    label = models.CharField(max_length=100)
    public_key = models.TextField()
    fingerprint = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "SSH public key"
        verbose_name_plural = "SSH public keys"

    def __str__(self):
        return f"{self.user_id}:{self.label}"


class TwoFactor(models.Model):
    """
    TOTP second factor for a customer account. The secret is encrypted at
    rest and recovery codes are kept only as hashes (each usable once).
    """

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="two_factor")
    secret = EncryptedCharField(max_length=64)
    recovery_hashes = models.JSONField(default=list)
    enabled_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"2FA for {self.user}"


class KnownDevice(models.Model):
    """A browser this person has signed in with before. A sign-in from one we have not seen tells them by email (a stolen password shows up as a new device)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="known_devices")
    fingerprint = models.CharField(max_length=64, help_text="A hash of the browser and system name. Never the network address.")
    label = models.CharField(max_length=120, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "fingerprint")
        ordering = ["-last_seen"]

    def __str__(self):
        return f"{self.user_id}: {self.label}"
