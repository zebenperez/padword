"""Request-scoped logging helpers for the REST API."""

import logging
from contextvars import ContextVar


request_ip = ContextVar("rest_api_request_ip", default="-")


def get_client_ip(request):
    """Return the direct peer IP without trusting client-controlled headers."""
    return request.META.get("REMOTE_ADDR", "-")


class RequestIPFilter(logging.Filter):
    """Expose the current REST API request IP to logging formatters."""

    def filter(self, record):
        record.ip = request_ip.get()
        return True


class RequestIPLoggingMixin:
    """Make the request IP available to all logs emitted during a DRF request."""

    def dispatch(self, request, *args, **kwargs):
        token = request_ip.set(get_client_ip(request))
        try:
            return super().dispatch(request, *args, **kwargs)
        finally:
            request_ip.reset(token)
