"""Remove URL credentials, query strings, and fragments from public tables.

This is URL sanitization, not anonymization of arbitrary text or URL paths.
Raw snapshots remain private and unchanged.
"""

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

_URL = re.compile(r"(?:https?:)?//[^\s<>\"']+|/[^\s<>\"']*[?#][^\s<>\"']*", re.IGNORECASE)


def public_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        if parsed.hostname is None:
            if not parsed.scheme and parsed.path.startswith("/"):
                return parsed.path
            return "[invalid-url]"
        host = parsed.hostname
        if ":" in host:
            host = f"[{host}]"
        if parsed.port is not None:
            host = f"{host}:{parsed.port}"
        return urlunsplit((parsed.scheme, host, parsed.path, "", ""))
    except ValueError:
        return "[invalid-url]"


def public_value(value: Any) -> Any:
    if isinstance(value, str):
        return _URL.sub(lambda match: public_url(match.group()), value)
    if isinstance(value, dict):
        sanitized = {}
        for key, item in value.items():
            new_key = public_value(key)
            if new_key in sanitized:
                raise ValueError("URL sanitization would collapse distinct dictionary keys")
            sanitized[new_key] = public_value(item)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [public_value(item) for item in value]
    return value
