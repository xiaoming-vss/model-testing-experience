"""Performance case HTTP methods shared by the YAML reader and the execution model."""

from enum import StrEnum


class HttpMethod(StrEnum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"


def normalize_method(value: object) -> HttpMethod:
    if not isinstance(value, str) or not value.isascii():
        raise ValueError("Invalid HTTP method")
    return HttpMethod(value.strip().upper())
