"""Service-module extension registry (ARCHITECTURE.md §6).

The `jobs` app never imports a module extension directly. It looks the job's
`service_module.code` up here and gets the model, form and template registered
by that module's `AppConfig.ready()`.

Contracts:
- one extension row per job (`OneToOneField(Job, primary_key=True)`)
- the extension must belong to the job's own module
- disabled modules stay readable/editable for existing jobs; only new job
  creation is blocked (handled by `jobs.create_job`)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.db import transaction

from apps.core.models import AuditLog
from apps.core.services.audit import record_audit, snapshot

if TYPE_CHECKING:  # pragma: no cover - typing only
    from django import forms
    from django.db import models

    from apps.jobs.models import Job


class RegistryError(Exception):
    """Raised when a module extension is requested without a registration."""


class ModuleMismatchError(Exception):
    """Raised when an extension is attached to a job of another module."""


@dataclass(frozen=True)
class ServiceModuleConfig:
    code: str
    label: str
    model: type[models.Model]
    form: type[forms.ModelForm]
    template: str
    checklist: tuple[str, ...] = ()


_REGISTRY: dict[str, ServiceModuleConfig] = {}


def register(config: ServiceModuleConfig) -> None:
    """Register (or replace) a module config. Called from `AppConfig.ready()`."""
    _REGISTRY[config.code] = config


def get_config(code: str | None) -> ServiceModuleConfig | None:
    return _REGISTRY.get(code or "")


def registered_codes() -> tuple[str, ...]:
    return tuple(_REGISTRY)


def get_extension(job: Job) -> tuple[ServiceModuleConfig | None, Any | None]:
    """Return the module config and the job's extension row (or None)."""
    config = get_config(job.service_module.code)
    if config is None:
        return None, None
    return config, config.model.objects.filter(job=job).first()


def bound_form(job: Job, *, data=None, instance=None):
    """Return `(config, extension, form)` for a job, or `(None, None, None)`."""
    config, extension = get_extension(job)
    if config is None:
        return None, None, None
    if instance is None:
        instance = extension
    return config, extension, config.form(data=data, instance=instance)


def _audited_fields(config: ServiceModuleConfig) -> list[str]:
    return [
        field.name
        for field in config.model._meta.concrete_fields
        if field.name not in {"job", "id"}
    ]


def save_extension(
    job: Job,
    form: forms.ModelForm,
    *,
    actor=None,
    request=None,
):
    """Validate+save an extension form, enforcing the job/module contract."""
    from apps.jobs.services.exceptions import WorkflowError

    config = get_config(job.service_module.code)
    if config is None:
        raise RegistryError(f"No module details are registered for {job.service_module.code}.")
    if not isinstance(form, config.form):
        raise ModuleMismatchError("The submitted form does not match the job's module.")
    if job.service_module.code != config.code:
        raise ModuleMismatchError("The extension does not belong to this job's module.")

    fields = _audited_fields(config)
    with transaction.atomic():
        extension = form.save(commit=False)
        if extension.pk and extension.job_id != job.pk:
            raise ModuleMismatchError("The extension row belongs to another job.")
        if extension.job_id is None:
            extension.job = job
        extension.full_clean()
        if extension.job.service_module.code != config.code:
            raise WorkflowError("The module details do not match this job's service module.")
        created = extension._state.adding
        before = None if created else snapshot(extension, fields)
        extension.save()
        record_audit(
            action=AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE,
            entity_type=config.model._meta.label,
            entity_id=job.pk,
            actor=actor,
            before=before,
            after=snapshot(extension, fields),
            request=request,
        )
    return extension
