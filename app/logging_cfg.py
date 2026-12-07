"""Structured JSON logging with request ID correlation and PII/secret redaction."""
import contextvars
import json
import logging
import re
import time

request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_SECRET_PATTERNS = [
    (re.compile(r"(GEMINI_API_KEY|api_key|token|password|secret|authorization)\s*[:=]\s*[^\s,;\"']+", re.I), r"\1=[REDACTED]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\bAQ\.[0-9A-Za-z_-]{20,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[CARD]"),
    (re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"), "[AADHAAR]"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]"),
]


def redact_sensitive(text: str) -> str:
    """Redact potential API keys, secrets, and PII from log strings."""
    for rx, tag in _SECRET_PATTERNS:
        text = rx.sub(tag, text)
    return text


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with request_id and timestamp."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": round(time.time(), 3),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_ctx.get("-"),
            "msg": redact_sensitive(record.getMessage()),
        }
        for attr in ("module_name", "event", "method", "path", "status_code", "latency_ms"):
            val = getattr(record, attr, None)
            if val is not None:
                payload[attr] = val
        if record.exc_info:
            payload["exc"] = redact_sensitive(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def setup_logging(level: str = "INFO") -> logging.Logger:
    """Configure root logger for structured JSON output."""
    logger = logging.getLogger("au_aegis")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False
    return logger


logger = setup_logging()

