"""
TaskIQ broker middleware.

Registers an error handler that writes permanently-failed email tasks to the
Dead Letter Queue after all retries are exhausted.

Call register_middleware(broker) once at worker startup — done in main.py
lifespan and in the worker command entrypoint.
"""
import logging
from taskiq import TaskiqMessage, TaskiqResult

logger = logging.getLogger(__name__)


def register_middleware(broker) -> None:
    """
    Attach a post-execute hook to the broker.
    When send_email_task fails on its final retry, this hook writes the
    failure to the dead_letter_jobs table via _write_to_dlq().
    """

    @broker.on_event("task_error")
    async def on_task_error(message: TaskiqMessage, result: TaskiqResult) -> None:
        """
        Called by TaskIQ after a task has failed AND exhausted its retries.
        We check if it's an email task and write to DLQ.
        """
        task_name = message.task_name

        if task_name != "app.tasks.emails:send_email_task":
            return  # Only handle email task failures here

        kwargs = message.kwargs or {}
        to_email = kwargs.get("to_email", "unknown")
        subject = kwargs.get("subject", "")
        body = kwargs.get("body", "")
        tenant_id = kwargs.get("tenant_id", "")
        error_msg = str(result.error) if result.error else "Unknown error"

        logger.error(
            f"[MIDDLEWARE] Final failure for send_email_task "
            f"to={to_email} tenant={tenant_id}: {error_msg}"
        )

        try:
            from app.tasks.emails import _write_to_dlq
            await _write_to_dlq(
                to_email=to_email,
                subject=subject,
                body=body,
                tenant_id=tenant_id,
                error=error_msg,
                retry_count=kwargs.get("retry_count", 3),
            )
        except Exception as exc:
            logger.critical(f"[MIDDLEWARE] DLQ write failed: {exc}")
