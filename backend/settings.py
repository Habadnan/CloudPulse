"""Fail-closed runtime configuration; local development remains the default."""
import os
from urllib.parse import urlsplit
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    storage: str
    origin: str | None
    project: str | None
    database: str

    @classmethod
    def from_environment(cls):
        storage = os.getenv('CLOUDPULSE_STORAGE', 'sqlite')
        if storage not in ('sqlite', 'firestore'):
            raise ValueError('CLOUDPULSE_STORAGE must be sqlite or firestore')
        hosted = bool(os.getenv('K_SERVICE'))
        if hosted and storage != 'firestore':
            raise ValueError('Cloud Run requires durable Firestore storage')
        origin = os.getenv('CLOUDPULSE_PUBLIC_ORIGIN')
        if origin:
            url = urlsplit(origin)
            if (url.scheme != 'https' or not url.hostname or url.username or url.password
                    or url.path not in ('', '/') or url.query or url.fragment or url.port not in (None, 443)):
                raise ValueError('CLOUDPULSE_PUBLIC_ORIGIN must be an HTTPS origin')
            origin = origin.rstrip('/')
        if hosted and not origin:
            raise ValueError('Cloud Run requires CLOUDPULSE_PUBLIC_ORIGIN')
        if hosted and os.getenv('FIRESTORE_EMULATOR_HOST'):
            raise ValueError('Emulator configuration is forbidden on Cloud Run')
        project = os.getenv('CLOUDPULSE_GCP_PROJECT')
        if storage == 'firestore' and not project:
            raise ValueError('Firestore requires CLOUDPULSE_GCP_PROJECT')
        return cls(storage, origin, project, os.getenv('CLOUDPULSE_FIRESTORE_DATABASE', '(default)'))

    @property
    def allowed_hosts(self):
        return [urlsplit(self.origin).hostname] if self.origin else ['localhost', '127.0.0.1', 'testserver']
