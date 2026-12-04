"""Library-style logging for tr_api — a named logger with a `NullHandler`
by default (standard library practice: a library stays silent unless the
caller opts in, so importing it never surprises anyone with stderr spam).

Covers operational events that the JSON error contract (`cli._emit_err`)
doesn't capture on its own: WS connect/disconnect failures, login/refresh
attempts and their outcomes, and the full traceback behind any uncaught
CLI exception. Call `configure_from_env()` once, from a CLI entry point,
to actually write logs somewhere.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger("tr_api")
logger.addHandler(logging.NullHandler())

_configured = False


def configure_from_env() -> None:
    """Attach a file handler if TR_API_LOG_FILE is set. Safe to call more
    than once (a second call is a no-op) and safe to call even when the
    env var is absent (logger just stays silent, same as before).
    """
    global _configured
    if _configured:
        return
    _configured = True

    log_file = os.environ.get("TR_API_LOG_FILE")
    if not log_file:
        return

    level_name = os.environ.get("TR_API_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    try:
        handler = logging.FileHandler(log_file)
    except OSError as e:
        import sys
        print(f"tr_api: could not open TR_API_LOG_FILE={log_file!r}: {e}", file=sys.stderr)
        return

    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    ))
    logger.addHandler(handler)
    logger.setLevel(level)
