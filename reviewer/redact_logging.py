"""Chapter 7, Topic 62: the redacting log filter, installed when the reviewer package is imported."""

from __future__ import annotations

import logging
import threading

from reviewer.redact import current, enabled


class RedactingFilter(logging.Filter):
    """Rewrites a record's message with its values already filled in and redacted."""
    _busy = threading.local()

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(self._busy, "on", False) or not enabled() or in_workflow():
            return True  # logged while redacting (by Presidio itself), or by deterministic workflow code
        self._busy.on = True
        try:
            record.msg, record.args = current().redact(record.getMessage(), "text"), ()
        finally:
            self._busy.on = False
        return True


def in_workflow() -> bool:
    try:
        from temporalio import workflow
    except ImportError:
        return False
    return workflow.in_workflow()


def install_log_filter() -> None:
    """Run the filter as each record is created. A filter added to a logger is
    skipped for records that propagate up from child loggers, so this is the
    one place that sees every record from every library."""
    original = logging.getLogRecordFactory()
    if getattr(original, "redacting", False):
        return
    log_filter = RedactingFilter()

    def factory(*args, **kwargs):
        record = original(*args, **kwargs)
        log_filter.filter(record)
        return record

    factory.redacting = True
    logging.setLogRecordFactory(factory)
