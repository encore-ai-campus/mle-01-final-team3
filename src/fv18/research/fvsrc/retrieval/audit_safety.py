"""Standard-library boundary for optional candidate diagnostics only."""
from functools import wraps
import logging


def audit_failure(operation, exc):
    # Do not log candidate text or let a broken log handler interrupt primary work.
    try:
        logging.getLogger(__name__).warning("candidate audit failed operation=%s error_type=%s",
                                            operation, type(exc).__name__)
    except Exception:
        pass


def optional_audit(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except Exception as exc:
            audit_failure(function.__qualname__, exc)
            return None
    return guarded
