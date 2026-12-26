"""
core/app_logging.py — Rotating file logger for Assistant Worker.

Import this early in main.py before any other module so every subsequent
logger.getLogger() call picks up the handler.

Log location:  %LOCALAPPDATA%\\AssistantWorker\\logs\\assistant_worker.log
Max size:      5 MB per file, keep 3 backups → 15 MB total cap
"""
from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


# What a key or token looks like on its own: Google, OpenAI, Anthropic, ElevenLabs, GitHub,
# Slack, AWS, signed web tokens and private key blocks.
KEY_SHAPES = re.compile(
    r"AIza[0-9A-Za-z_\-]{35}|ya29\.[0-9A-Za-z_\-]{20,}|\bsk-[0-9A-Za-z_\-]{16,}|\bsk_[0-9A-Za-z]{32,}"
    r"|\bgh[pousr]_[0-9A-Za-z]{30,}|\bgithub_pat_[0-9A-Za-z_]{40,}|\bxox[baprs]-[0-9A-Za-z\-]{10,}"
    r"|\bntn_[0-9A-Za-z]{20,}|\bsecret_[0-9A-Za-z]{40,}|\b1//0[0-9A-Za-z_\-]{20,}"
    r"|\bAKIA[0-9A-Z]{16}\b|\beyJ[0-9A-Za-z_\-]{8,}\.[0-9A-Za-z_\-]{8,}\.[0-9A-Za-z_\-]{8,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")
# A value given under a name that says it is secret: the name stays, the value goes.
_NAMED = re.compile(
    r"""(?i)((?:api[_\-]?key|apikey|access[_\-]?token|token|secret|password|passwd|x-goog-api-key|[?&]key)"""
    r"""["']?\s*[:=]\s*["']?)(?!\[REDACTED\])[^\s"'&,}]{6,}""")
_BEARER = re.compile(r"(?i)\bBearer\s+[0-9A-Za-z._~+/=\-]{6,}")


def redact(text: str) -> str:
    """The same text with keys, tokens and passwords taken out."""
    text = KEY_SHAPES.sub("[REDACTED]", str(text))
    text = _BEARER.sub("Bearer [REDACTED]", text)
    return _NAMED.sub(r"\1[REDACTED]", text)


class RedactingFormatter(logging.Formatter):
    """Redacts the finished line, so message, arguments and tracebacks are all covered."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """
    Configure root logger with a rotating file handler and (in dev) a console
    handler.  Safe to call multiple times — handlers are only added once.
    Returns the root logger.
    """
    # Import here to avoid circular-import if paths itself logs something
    from core.paths import LOGS_DIR

    log_file = LOGS_DIR / "assistant_worker.log"

    root = logging.getLogger()
    if root.handlers:
        return root  # already configured

    root.setLevel(level)

    fmt = RedactingFormatter(
        "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Rotating file handler — never fills the disk
    fh = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,   # 5 MB
        backupCount=3,
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)

    # Console handler only in development (no console in frozen windowed build)
    if not getattr(sys, "frozen", False):
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(fmt)
        root.addHandler(ch)

    root.info("=== Assistant Worker logging started ===")
    return root


def get_logger(name: str) -> logging.Logger:
    """Convenience wrapper — call setup_logging() first."""
    return logging.getLogger(name)
