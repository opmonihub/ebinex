"""Contrato do futuro transporte HTTP; não realiza requisições no scaffold."""

from collections.abc import Mapping
from typing import Any, Protocol


class HttpTransport(Protocol):
    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> Any: ...

    async def close(self) -> None: ...
