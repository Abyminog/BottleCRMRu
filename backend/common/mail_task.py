"""Disable mail-only work before publication and when draining old queues."""

from celery import Task
from django.conf import settings


class MailTask(Task):
    def apply_async(self, *args, **kwargs):
        if not settings.CLOSED_ACCESS:
            return super().apply_async(*args, **kwargs)

    def __call__(self, *args, **kwargs):
        if not settings.CLOSED_ACCESS:
            return super().__call__(*args, **kwargs)
