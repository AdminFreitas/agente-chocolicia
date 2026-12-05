from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

import httpx

T = TypeVar("T")
TRANSIENT_STATUS = {408, 425, 429, 500, 502, 503, 504}


def retry_call(
    operation: Callable[[], T],
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Repete apenas erros HTTP transitórios e falhas de transporte."""
    if attempts < 1:
        raise ValueError("attempts precisa ser >= 1")

    for attempt in range(attempts):
        try:
            return operation()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status not in TRANSIENT_STATUS or attempt == attempts - 1:
                raise
            retry_after = exc.response.headers.get("Retry-After")
            try:
                delay = min(float(retry_after), 30.0) if retry_after else base_delay * (2 ** attempt)
            except ValueError:
                delay = base_delay * (2 ** attempt)
            sleep(delay + random.uniform(0, 0.25))
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == attempts - 1:
                raise
            sleep(base_delay * (2 ** attempt) + random.uniform(0, 0.25))

    raise RuntimeError("Estado de retentativa inesperado.")
