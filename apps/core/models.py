import re

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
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


class Employee(models.Model):
    class EmploymentType(models.TextChoices):
        FULL_TIME = "full_time", _("Full time")
        PART_TIME = "part_time", _("Part time")
        CONTRACT = "contract", _("Contract")

    code = models.CharField(_("employee code"), max_length=20, unique=True, editable=False)
    user = models.OneToOneField(
        User,
        verbose_name=_("login account"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="employee",
    )
    full_name = models.CharField(_("full name"), max_length=150)
    phone = models.CharField(_("phone"), max_length=20, blank=True, db_index=True)
    designation = models.CharField(_("designation"), max_length=100, default="Technician")
    employment_type = models.CharField(
        _("employment type"),
        max_length=20,
        choices=EmploymentType.choices,
        default=EmploymentType.FULL_TIME,
    )
    joined_on = models.DateField(_("joined on"), null=True, blank=True)
    can_be_assigned_jobs = models.BooleanField(_("can be assigned jobs"), default=True)
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("employee")
        verbose_name_plural = _("employees")
        ordering = ["full_name"]

    def __str__(self):
        return f"{self.full_name} ({self.code})"

    def save(self, *args, **kwargs):
        if self.phone:
            self.phone = normalize_phone(self.phone)
        if not self.code:
            from apps.core.services.numbering import next_number

            self.code = next_number("employee", prefix="EMP", width=4)
        super().save(*args, **kwargs)

    def clean(self):
        if self.phone:
            try:
                self.phone = normalize_phone(self.phone)
            except ValueError as error:
                raise ValidationError({"phone": str(error)}) from error


class BusinessSettings(models.Model):
    class Theme(models.TextChoices):
        LIGHT = "light", _("Light")
        DARK = "dark", _("Dark")
        SYSTEM = "system", _("System")

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    business_name = models.CharField(_("business name"), max_length=150, default="TimeFix")
    owner_name = models.CharField(_("owner name"), max_length=150, blank=True)
    phone = models.CharField(_("phone"), max_length=20, blank=True)
    alt_phone = models.CharField(_("alternate phone"), max_length=20, blank=True)
    email = models.EmailField(_("email"), blank=True)
    address = models.TextField(_("address"), blank=True)
    currency = models.CharField(_("currency"), max_length=3, default="BDT", editable=False)
    timezone = models.CharField(_("timezone"), max_length=64, default="Asia/Dhaka")
    default_language = models.CharField(_("default language"), max_length=10, default="bn")
    default_theme = models.CharField(
        _("default theme"), max_length=10, choices=Theme.choices, default=Theme.SYSTEM
    )
    daily_job_limit = models.PositiveSmallIntegerField(_("daily job limit"), default=2)
    buffer_minutes = models.PositiveSmallIntegerField(_("buffer minutes"), default=30)
    default_job_duration_minutes = models.PositiveSmallIntegerField(
        _("default job duration (minutes)"), default=120
    )
    working_hours_start = models.TimeField(_("working hours start"), default="09:00")
    working_hours_end = models.TimeField(_("working hours end"), default="20:00")
    arrival_grace_minutes = models.PositiveSmallIntegerField(_("arrival grace minutes"), default=15)
    invoice_due_days = models.PositiveSmallIntegerField(_("invoice due days"), default=0)
    follow_up_default_days = models.PositiveSmallIntegerField(
        _("follow-up default days"), default=3
    )
    invoice_footer = models.TextField(_("invoice footer"), blank=True)
    quotation_terms = models.TextField(_("quotation terms"), blank=True)
    updated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("business settings")
        verbose_name_plural = _("business settings")
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="businesssettings_single_row"),
            models.CheckConstraint(
                condition=models.Q(daily_job_limit__gte=1) & models.Q(daily_job_limit__lte=50),
                name="businesssettings_daily_limit_range",
            ),
            models.CheckConstraint(
                condition=models.Q(buffer_minutes__lte=240),
                name="businesssettings_buffer_range",
            ),
            models.CheckConstraint(
                condition=models.Q(default_job_duration_minutes__gte=15)
                & models.Q(default_job_duration_minutes__lte=480),
                name="businesssettings_duration_range",
            ),
        ]

    def __str__(self):
        return self.business_name

    def save(self, *args, **kwargs):
        self.pk = 1
        existing = BusinessSettings.objects.filter(pk=1).only("created_at").first()
        if existing is not None and not kwargs.get("force_insert"):
            if self._state.adding:
                self.created_at = existing.created_at
            kwargs["force_update"] = True
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


class AuditLog(models.Model):
    class Action(models.TextChoices):
        CREATE = "create", _("Create")
        UPDATE = "update", _("Update")
        DELETE = "delete", _("Delete")
        STATUS_CHANGE = "status_change", _("Status change")
        LOGIN_FAILED = "login_failed", _("Login failed")
        PERMISSION_CHANGE = "permission_change", _("Permission change")
        EXPORT = "export", _("Export")
        OVERRIDE = "override", _("Override")
        ISSUE = "issue", _("Issue")
        VOID = "void", _("Void")
        PAYMENT = "payment", _("Payment")
        REFUND = "refund", _("Refund")

    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(_("action"), max_length=30, choices=Action.choices)
    entity_type = models.CharField(_("entity type"), max_length=80)
    entity_id = models.CharField(_("entity id"), max_length=40, blank=True)
    before = models.JSONField(_("before"), null=True, blank=True)
    after = models.JSONField(_("after"), null=True, blank=True)
    reason = models.TextField(_("reason"), blank=True)
    ip_address = models.GenericIPAddressField(_("IP address"), null=True, blank=True)
    user_agent = models.CharField(_("user agent"), max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("audit log")
        verbose_name_plural = _("audit log")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["entity_type", "entity_id"]),
            models.Index(fields=["actor", "created_at"]),
        ]

    def __str__(self):
        return f"{self.action} {self.entity_type}:{self.entity_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Audit log entries are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit log entries cannot be deleted.")


class DocumentSequence(models.Model):
    scope = models.CharField(_("scope"), max_length=30)
    period_year = models.SmallIntegerField(_("period year"), default=0)
    last_number = models.PositiveIntegerField(_("last number"), default=0)

    class Meta:
        verbose_name = _("document sequence")
        verbose_name_plural = _("document sequences")
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "period_year"], name="documentsequence_unique"
            ),
        ]

    def __str__(self):
        return f"{self.scope}/{self.period_year}: {self.last_number}"
