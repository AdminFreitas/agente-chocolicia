import json

import httpx
import pytest

from chocolicia_agent.llm import parse_json_object
from chocolicia_agent.retry import retry_call


def test_parse_valid_json():
    assert parse_json_object('{"title":"Bolo de cenoura"}') == {"title": "Bolo de cenoura"}


def test_parse_json_inside_markdown_fence():
    assert parse_json_object(' ```json\n{"title":"Torta"}\n``` ') == {"title": "Torta"}


def test_retry_transient_status_then_success():
    calls = {"count": 0}

    def operation():
        calls["count"] += 1
        if calls["count"] == 1:
            request = httpx.Request("GET", "https://example.test")
            response = httpx.Response(429, request=request)
            raise httpx.HTTPStatusError("rate limited", request=request, response=response)
        return "ok"

    assert retry_call(operation, attempts=2, sleep=lambda _: None) == "ok"
    assert calls["count"] == 2


def test_do_not_retry_client_error():
    request = httpx.Request("GET", "https://example.test")
    response = httpx.Response(400, request=request)
    calls = {"count": 0}

    def operation():
        calls["count"] += 1
        raise httpx.HTTPStatusError("bad request", request=request, response=response)

    with pytest.raises(httpx.HTTPStatusError):
        retry_call(operation, attempts=3, sleep=lambda _: None)
    assert calls["count"] == 1
