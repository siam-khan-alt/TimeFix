from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.finance.money import money


class Quotation(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        SENT = "sent", _("Sent")
        ACCEPTED = "accepted", _("Accepted")
        REJECTED = "rejected", _("Rejected")
        EXPIRED = "expired", _("Expired")

    number = models.CharField(_("number"), max_length=24, unique=True, editable=False)
    customer = models.ForeignKey(
        "customers.Customer",
        verbose_name=_("customer"),
        on_delete=models.PROTECT,
        related_name="quotations",
    )
    job = models.ForeignKey(
        "jobs.Job",
        verbose_name=_("job"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="quotations",
    )
    status = models.CharField(
        _("status"), max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    issue_date = models.DateField(_("issue date"), default=timezone.localdate)
    valid_until = models.DateField(_("valid until"), null=True, blank=True)
    subtotal = models.DecimalField(_("subtotal"), max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(_("discount"), max_digits=12, decimal_places=2, default=0)
    total_amount = models.DecimalField(_("total"), max_digits=12, decimal_places=2, default=0)
    notes = models.TextField(_("notes"), blank=True)
    terms = models.TextField(_("terms"), blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("quotation")
        verbose_name_plural = _("quotations")
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "issue_date"]),
            models.Index(fields=["customer", "status"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(subtotal__gte=0), name="quotation_subtotal_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0),
                name="quotation_discount_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0), name="quotation_total_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__lte=F("subtotal")),
                name="quotation_discount_within_subtotal",
            ),
        ]

    def __str__(self) -> str:
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            from apps.core.services.numbering import next_number

            self.number = next_number(
                "quotation",
                prefix="QTN",
                width=4,
                annual=True,
                on_date=self.issue_date or timezone.localdate(),
            )
        super().save(*args, **kwargs)

    def is_editable(self) -> bool:
        return self.status == self.Status.DRAFT

    def is_expired(self) -> bool:
        return bool(
            self.valid_until
            and self.status in {self.Status.DRAFT, self.Status.SENT}
            and self.valid_until < timezone.localdate()
        )


class QuotationLine(models.Model):
    quotation = models.ForeignKey(
        Quotation,
        verbose_name=_("quotation"),
        on_delete=models.CASCADE,
        related_name="lines",
    )
    description = models.CharField(_("description"), max_length=255)
    quantity = models.DecimalField(_("quantity"), max_digits=10, decimal_places=2)
    unit_price = models.DecimalField(_("unit price"), max_digits=12, decimal_places=2)
    line_total = models.DecimalField(_("line total"), max_digits=12, decimal_places=2, default=0)
    sort_order = models.PositiveSmallIntegerField(_("sort order"), default=0)

    class Meta:
        verbose_name = _("quotation line")
        verbose_name_plural = _("quotation lines")
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="quotationline_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0), name="quotationline_price_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(line_total__gte=0), name="quotationline_total_non_negative"
            ),
        ]

    def __str__(self) -> str:
        return self.description

    def save(self, *args, **kwargs):
        self.line_total = money(self.quantity * self.unit_price)
        super().save(*args, **kwargs)


class Invoice(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        ISSUED = "issued", _("Issued")
        PARTIALLY_PAID = "partially_paid", _("Partially paid")
        PAID = "paid", _("Paid")
        VOID = "void", _("Void")

    number = models.CharField(
        _("number"), max_length=24, unique=True, null=True, blank=True, editable=False
    )
    customer = models.ForeignKey(
        "customers.Customer",
        verbose_name=_("customer"),
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    job = models.ForeignKey(
        "jobs.Job",
        verbose_name=_("job"),
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    quotation = models.ForeignKey(
        Quotation,
        verbose_name=_("quotation"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoices",
    )
    status = models.CharField(
        _("status"), max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    issue_date = models.DateField(_("issue date"), null=True, blank=True)
    due_date = models.DateField(_("due date"), null=True, blank=True)
    subtotal = models.DecimalField(_("subtotal"), max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(_("discount"), max_digits=12, decimal_places=2, default=0)
    total_amount = models.DecimalField(_("total"), max_digits=12, decimal_places=2, default=0)
    amount_paid = models.DecimalField(_("amount paid"), max_digits=12, decimal_places=2, default=0)
    balance = models.DecimalField(_("balance"), max_digits=12, decimal_places=2, default=0)
    notes = models.TextField(_("notes"), blank=True)
    terms = models.TextField(_("terms"), blank=True)
    voided_at = models.DateTimeField(_("voided at"), null=True, blank=True)
    void_reason = models.TextField(_("void reason"), blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("invoice")
        verbose_name_plural = _("invoices")
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "issue_date"]),
            models.Index(fields=["customer", "status"]),
            models.Index(fields=["due_date"]),
            models.Index(fields=["status", "balance"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["job"],
                condition=~Q(status="void"),
                name="one_active_invoice_per_job",
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0), name="invoice_subtotal_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0),
                name="invoice_discount_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__lte=F("subtotal")),
                name="invoice_discount_within_subtotal",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0), name="invoice_total_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(amount_paid__gte=0), name="invoice_paid_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(balance__gte=0), name="invoice_balance_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(balance=F("total_amount") - F("amount_paid")),
                name="invoice_balance_matches_total",
            ),
        ]

    def __str__(self) -> str:
        return self.number or f"Invoice draft #{self.pk}"

    def save(self, *args, **kwargs):
        if self.number is None and self.status not in {self.Status.DRAFT, self.Status.VOID}:
            from apps.core.services.numbering import next_number

            self.number = next_number(
                "invoice",
                prefix="INV",
                width=4,
                annual=True,
                on_date=self.issue_date or timezone.localdate(),
            )
        super().save(*args, **kwargs)

    def is_editable(self) -> bool:
        return self.status == self.Status.DRAFT

    def is_overdue(self) -> bool:
        return bool(
            self.status in {self.Status.ISSUED, self.Status.PARTIALLY_PAID}
            and self.balance > 0
            and self.due_date
            and self.due_date < timezone.localdate()
        )


class InvoiceLine(models.Model):
    class Kind(models.TextChoices):
        LABOR = "labor", _("Labor")
        PART = "part", _("Part")
        OTHER = "other", _("Other")

    invoice = models.ForeignKey(
        Invoice,
        verbose_name=_("invoice"),
        on_delete=models.CASCADE,
        related_name="lines",
    )
    kind = models.CharField(_("kind"), max_length=10, choices=Kind.choices, default=Kind.OTHER)
    description = models.CharField(_("description"), max_length=255)
    quantity = models.DecimalField(_("quantity"), max_digits=10, decimal_places=2)
    unit_price = models.DecimalField(_("unit price"), max_digits=12, decimal_places=2)
    line_total = models.DecimalField(_("line total"), max_digits=12, decimal_places=2, default=0)
    job_part = models.ForeignKey(
        "jobs.JobPart",
        verbose_name=_("job part"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoice_lines",
    )
    sort_order = models.PositiveSmallIntegerField(_("sort order"), default=0)

    class Meta:
        verbose_name = _("invoice line")
        verbose_name_plural = _("invoice lines")
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="invoiceline_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0), name="invoiceline_price_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(line_total__gte=0), name="invoiceline_total_non_negative"
            ),
        ]

    def __str__(self) -> str:
        return self.description

    def save(self, *args, **kwargs):
        self.line_total = money(self.quantity * self.unit_price)
        super().save(*args, **kwargs)


class Payment(models.Model):
    class Type(models.TextChoices):
        PAYMENT = "payment", _("Payment")
        REFUND = "refund", _("Refund")

    class Method(models.TextChoices):
        CASH = "cash", _("Cash")
        BKASH = "bkash", _("bKash")
        NAGAD = "nagad", _("Nagad")
        BANK = "bank", _("Bank")
        OTHER = "other", _("Other")

    number = models.CharField(_("number"), max_length=24, unique=True, editable=False)
    invoice = models.ForeignKey(
        Invoice,
        verbose_name=_("invoice"),
        on_delete=models.PROTECT,
        related_name="payments",
    )
    payment_type = models.CharField(
        _("type"), max_length=10, choices=Type.choices, default=Type.PAYMENT
    )
    amount = models.DecimalField(_("amount"), max_digits=12, decimal_places=2)
    method = models.CharField(
        _("method"), max_length=20, choices=Method.choices, default=Method.CASH
    )
    reference = models.CharField(_("reference"), max_length=100, blank=True)
    paid_at = models.DateTimeField(_("paid at"), default=timezone.now)
    received_by = models.ForeignKey(
        "core.Employee",
        verbose_name=_("received by"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payments_received",
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("recorded by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    notes = models.TextField(_("notes"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("payment")
        verbose_name_plural = _("payments")
        ordering = ["-paid_at", "-id"]
        indexes = [
            models.Index(fields=["invoice", "paid_at"]),
            models.Index(fields=["payment_type", "paid_at"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
        ]

    def __str__(self) -> str:
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            prefix = "RCPT" if self.payment_type == self.Type.PAYMENT else "RFND"
            from apps.core.services.numbering import next_number

            self.number = next_number(
                "payment" if prefix == "RCPT" else "refund",
                prefix=prefix,
                width=4,
                annual=True,
                on_date=timezone.localdate(self.paid_at),
            )
        super().save(*args, **kwargs)


class ExpenseCategory(models.Model):
    """Owner-editable expense category (DATABASE.md §8.6, FINANCE.md §8)."""

    name = models.CharField(_("name"), max_length=100, unique=True)
    is_active = models.BooleanField(_("active"), default=True)
    sort_order = models.PositiveSmallIntegerField(_("sort order"), default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("expense category")
        verbose_name_plural = _("expense categories")
        ordering = ["sort_order", "name"]

    def __str__(self) -> str:
        return self.name


class Expense(models.Model):
    """An expense row: job-linked = direct cost, otherwise operating (FINANCE.md §8)."""

    expense_date = models.DateField(_("date"), default=timezone.localdate, db_index=True)
    category = models.ForeignKey(
        ExpenseCategory,
        verbose_name=_("category"),
        on_delete=models.PROTECT,
        related_name="expenses",
    )
    amount = models.DecimalField(_("amount"), max_digits=12, decimal_places=2)
    paid_to = models.CharField(_("paid to"), max_length=150, blank=True)
    method = models.CharField(
        _("method"), max_length=20, choices=Payment.Method.choices, default=Payment.Method.CASH
    )
    description = models.CharField(_("description"), max_length=255, blank=True)
    job = models.ForeignKey(
        "jobs.Job",
        verbose_name=_("job"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expenses",
        help_text=_("Linking a job makes this a direct job cost."),
    )
    employee = models.ForeignKey(
        "core.Employee",
        verbose_name=_("employee"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expenses",
        help_text=_("For salary/advance payments."),
    )
    equipment = models.ForeignKey(
        "equipment.Equipment",
        verbose_name=_("equipment"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expenses",
        help_text=_("Informational link; the expense is the profit record."),
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("recorded by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("expense")
        verbose_name_plural = _("expenses")
        ordering = ["-expense_date", "-id"]
        indexes = [
            models.Index(fields=["expense_date"]),
            models.Index(fields=["category", "expense_date"]),
            models.Index(fields=["job"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.expense_date} · {self.category} · {self.amount}"

    @property
    def is_direct_cost(self) -> bool:
        return self.job_id is not None

    def delete(self, *args, **kwargs):
        """No hard deletions: corrections are audited edits (FINANCE.md §8)."""
        from apps.finance.services.exceptions import FinanceError

        raise FinanceError("Expenses cannot be deleted; correct the amount instead.")
