import re

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


def normalize_phone(value):
    if value is None:
        raise ValueError("Enter a valid phone number.")
    cleaned = re.sub(r"[\s\-()]", "", str(value).strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if cleaned.startswith("+"):
        digits = cleaned[1:]
        if not digits.isdigit():
            raise ValueError("Enter a valid phone number.")
        cleaned = "+" + digits
    else:
        if not cleaned.isdigit():
            raise ValueError("Enter a valid phone number.")
    if not cleaned or len(cleaned) > 20:
        raise ValueError("Enter a valid phone number.")
    return cleaned


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, phone, full_name, password, **extra_fields):
        if not phone:
            raise ValueError("The phone number is required.")
        if not full_name or not full_name.strip():
            raise ValueError("The full name is required.")
        email = extra_fields.get("email")
        if email:
            extra_fields["email"] = self.normalize_email(email)
        user = self.model(
            phone=normalize_phone(phone),
            full_name=full_name.strip(),
            **extra_fields,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, phone, full_name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("role", User.Role.TECHNICIAN)
        return self._create_user(phone, full_name, password, **extra_fields)

    def create_superuser(self, phone, full_name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.OWNER)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(phone, full_name, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        OWNER = "owner", _("Owner")
        MANAGER = "manager", _("Manager")
        TECHNICIAN = "technician", _("Technician")
        ACCOUNTS = "accounts", _("Accounts")

    class Theme(models.TextChoices):
        LIGHT = "light", _("Light")
        DARK = "dark", _("Dark")
        SYSTEM = "system", _("System")

    class Language(models.TextChoices):
        BENGALI = "bn", _("Bengali")
        ENGLISH = "en", _("English")

    phone = models.CharField(_("phone"), max_length=20, unique=True, db_index=True)
    full_name = models.CharField(_("full name"), max_length=150)
    email = models.EmailField(_("email address"), blank=True, null=True, unique=True)
    role = models.CharField(
        _("role"),
        max_length=20,
        choices=Role.choices,
        default=Role.TECHNICIAN,
    )
    theme_preference = models.CharField(
        _("theme preference"),
        max_length=10,
        choices=Theme.choices,
        default=Theme.SYSTEM,
    )
    language = models.CharField(
        _("language"),
        max_length=10,
        choices=Language.choices,
        default=Language.BENGALI,
    )
    is_active = models.BooleanField(_("active"), default=True)
    is_staff = models.BooleanField(_("staff status"), default=False)
    date_joined = models.DateTimeField(_("date joined"), default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "phone"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        verbose_name = _("user")
        verbose_name_plural = _("users")
        ordering = ["full_name", "phone"]

    def __str__(self):
        return f"{self.full_name} ({self.phone})"

    def save(self, *args, **kwargs):
        self.phone = normalize_phone(self.phone)
        self.full_name = self.full_name.strip()
        if self.email:
            self.email = self.email.strip().lower()
        else:
            self.email = None
        super().save(*args, **kwargs)

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.full_name.split()[0] if self.full_name else self.phone
