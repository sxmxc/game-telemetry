import asyncio
import hashlib
import json
import math
import re

from fastapi import Request
from pydantic import ValidationError

from .config import Settings
from .models import EventBatch
from .storage import encode_json

TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d{1,6})?([Zz]|[+-]\d{2}:\d{2})")
KEY = re.compile(r"tlm_[A-Za-z0-9_-]{43}")


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str, *, headers=None, fields=None):
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers
        self.fields = fields


def invalid_json_value(message: str) -> None:
    raise ValueError(message)


def unique_object(pairs: list[tuple]) -> dict:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("JSON objects must use unique field names")
    return value


async def read_body(request: Request, limit: int, timeout: float) -> bytearray:
    oversized = APIError(413, "body_too_large", f"Request body exceeds {limit} bytes.")
    if request.headers.get("content-length", "").isdigit():
        length = request.headers["content-length"]
        if len(length) > 12 or int(length) > limit:
            raise oversized
    body = bytearray()
    try:
        async with asyncio.timeout(timeout):
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    raise oversized
                body.extend(chunk)
    except TimeoutError:
        raise APIError(408, "body_timeout", "Request body took too long to arrive.") from None
    return body


def validation_error(error: ValidationError) -> APIError:
    fields = [
        {"path": list(item["loc"][:-1] if item["type"] == "extra_forbidden" else item["loc"]),
         "message": item["msg"]}
        for item in error.errors(include_url=False, include_context=False, include_input=False)
    ]
    return APIError(422, "validation_error", "Check the highlighted request fields.", fields=fields)


def check_properties(root: dict, settings: Settings) -> None:
    remaining = settings.max_property_nodes
    stack = [(root, 1)]
    while stack:
        value, depth = stack.pop()
        remaining -= 1
        if remaining < 0 or depth > settings.max_property_depth:
            raise ValueError("Properties exceed the configured depth or node count.")
        if isinstance(value, dict):
            for key in value:
                key.encode("utf-8")
            stack.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            stack.extend((item, depth + 1) for item in value)
        elif isinstance(value, str):
            value.encode("utf-8")
        elif type(value) is int and not -(2**63) <= value < 2**63:
            raise ValueError("Property integers must fit in a signed 64-bit integer.")
        elif type(value) is float and not math.isfinite(value):
            raise ValueError("Property numbers must be finite.")


def validate_batch(body: bytearray, settings: Settings) -> list:
    try:
        value = json.loads(
            body.decode("utf-8"), object_pairs_hook=unique_object,
            parse_constant=invalid_json_value,
        )
    except (ValueError, RecursionError):
        raise APIError(422, "invalid_json", "Send a valid UTF-8 JSON object with unique field names.") from None
    items = value.get("events") if isinstance(value, dict) else None
    if isinstance(items, list):
        if len(items) > settings.max_batch_events:
            raise APIError(413, "batch_too_large", f"Send at most {settings.max_batch_events} events per request.")
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            try:
                size = len(encode_json(item))
            except (ValueError, RecursionError):
                raise APIError(422, "invalid_event", f"Event {index + 1} contains unsupported JSON values.") from None
            if size > settings.max_event_bytes:
                raise APIError(413, "event_too_large", f"Event {index + 1} exceeds the configured size limit.")
            ts = item.get("timestamp")
            if not isinstance(ts, str) or not TIMESTAMP.fullmatch(ts):
                raise APIError(422, "invalid_timestamp", f"Event {index + 1} requires an RFC 3339 timestamp with an offset.")
    try:
        batch = EventBatch.model_validate(value)
    except ValidationError as error:
        raise validation_error(error) from None
    result = []
    for index, event in enumerate(batch.events):
        try:
            check_properties(event.properties, settings)
            data = event.model_dump(mode="json")
            for field in data.values():
                if isinstance(field, str):
                    field.encode("utf-8")
            serialized = encode_json(data)
            properties = encode_json(event.properties)
        except (ValueError, RecursionError) as error:
            message = str(error) if type(error) is ValueError else "Use valid, bounded JSON and Unicode text."
            raise APIError(422, "invalid_event", f"Event {index + 1}. {message}") from None
        result.append((event, properties, hashlib.sha256(serialized.encode()).hexdigest()))
    return result
