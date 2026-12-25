from __future__ import annotations

import asyncio
import sys
import threading
import traceback
from types import TracebackType
from typing import Optional

from src.logging.incident_forwarding_service import (
    forward_asyncio_exception_context_to_telegram,
    forward_unhandled_exception_to_telegram,
)
from src.logging.logger import get_application_logger
from src.logging.secret_masking import mask_secrets

logger = get_application_logger(__name__)

_asyncio_exception_hooks_installed = False


def install_application_exception_hooks() -> None:
    sys.excepthook = _sys_unhandled_exception_hook
    threading.excepthook = _threading_unhandled_exception_hook


def install_asyncio_unhandled_exception_handler(event_loop: asyncio.AbstractEventLoop) -> None:
    global _asyncio_exception_hooks_installed

    if _asyncio_exception_hooks_installed:
        return

    previous_handler = event_loop.get_exception_handler()

    def asyncio_unhandled_exception_handler(
            loop: asyncio.AbstractEventLoop,
            context: dict[str, object],
    ) -> None:
        if _is_benign_asyncio_connection_reset(context):
            logger.debug(
                "[ASYNCIO][CALLBACK] Ignored remote connection reset during transport shutdown: %s",
                context.get("exception"),
            )
            return
        forward_asyncio_exception_context_to_telegram(context)
        if previous_handler is not None:
            previous_handler(loop, context)
        else:
            loop.default_exception_handler(context)

    event_loop.set_exception_handler(asyncio_unhandled_exception_handler)
    _asyncio_exception_hooks_installed = True


def _is_benign_asyncio_connection_reset(context: dict[str, object]) -> bool:
    exception = context.get("exception")
    if not isinstance(exception, ConnectionResetError):
        return False
    handle = context.get("handle")
    handle_representation = "" if handle is None else repr(handle)
    message = context.get("message")
    message_text = message if isinstance(message, str) else ""
    callback_text = f"{handle_representation} {message_text}"
    return "_call_connection_lost" in callback_text


def _sys_unhandled_exception_hook(
        exception_type: type[BaseException],
        exception_value: BaseException,
        exception_traceback: Optional[TracebackType],
) -> None:
    if not issubclass(exception_type, KeyboardInterrupt):
        forward_unhandled_exception_to_telegram(
            exception_type=exception_type,
            exception_value=exception_value,
            exception_traceback=exception_traceback,
            origin_label="sys.excepthook",
        )

    _write_masked_traceback_to_stderr(
        exception_type=exception_type,
        exception_value=exception_value,
        exception_traceback=exception_traceback,
    )


def _threading_unhandled_exception_hook(hook_arguments: threading.ExceptHookArgs) -> None:
    forward_unhandled_exception_to_telegram(
        exception_type=hook_arguments.exc_type,
        exception_value=hook_arguments.exc_value,
        exception_traceback=hook_arguments.exc_traceback,
        origin_label=f"threading.excepthook thread={hook_arguments.thread.name!r}",
    )

    _write_masked_traceback_to_stderr(
        exception_type=hook_arguments.exc_type,
        exception_value=hook_arguments.exc_value,
        exception_traceback=hook_arguments.exc_traceback,
    )


def _write_masked_traceback_to_stderr(
        exception_type: type[BaseException],
        exception_value: Optional[BaseException],
        exception_traceback: Optional[TracebackType],
) -> None:
    traceback_text = "".join(traceback.format_exception(exception_type, exception_value, exception_traceback))
    sys.stderr.write(mask_secrets(traceback_text))
