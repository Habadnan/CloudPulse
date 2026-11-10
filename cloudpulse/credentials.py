"""Permission-restricted local JSON credentials. Never print secret contents."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit


def validate_api_url(value):
    url = urlsplit(value)
    if (url.scheme not in ('http', 'https') or not url.hostname or
            (url.scheme == 'http' and url.hostname not in ('127.0.0.1', 'localhost')) or
            url.username or url.password or url.query or url.fragment or url.path not in ('', '/')):
        raise ValueError('API URL requires HTTPS, except loopback HTTP for development')
    _ = url.port  # Validate malformed ports before making a request.
    return value.rstrip('/')


def read_private(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor) as source:
        metadata = os.fstat(source.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o077 or metadata.st_uid != os.getuid():
            raise ValueError('Credential file must be owned by this user with mode 0600 (or 0400)')
        return json.load(source)


@contextmanager
def private_destination(path):
    """Reserve output before consuming a one-use secret; refuse overwrite/symlinks."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, 'w') as target:
            yield target
            target.flush()
            os.fsync(target.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def write_private(path, payload):
    with private_destination(path) as target:
        json.dump(payload, target)
        target.write('\n')


def read_agent(path):
    from uuid import UUID
    value = read_private(path)
    if not isinstance(value, dict):
        raise ValueError('Invalid agent credentials')
    UUID(value['agent_id'])
    if not isinstance(value['token'], str) or len(value['token']) < 32:
        raise ValueError('Invalid agent credential')
    if not isinstance(value['location'], str) or not value['location']:
        raise ValueError('Invalid assigned location')
    value['api_url'] = validate_api_url(value['api_url'])
    return value
