"""Small read-only adapter around the existing TTLock wrapper."""
from django.conf import settings

from web.ttlock import TTLock


class TTLockReadOnlyClient:
    def __init__(self, access_token):
        if not access_token:
            raise ValueError('El proyecto no tiene un token TTLock válido.')
        self.client = TTLock(settings.TTLOCK_CLIENT, access_token)

    def list_locks(self):
        return list(self.client.lock_get_all())

    def list_gateways(self):
        return list(self.client.get_gateway_generator(pageSize=200))
