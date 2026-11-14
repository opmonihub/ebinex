from ebinex_sdk._context import ClientContext
from ebinex_sdk.config import ClientConfig


class Service:
    def __init__(self, config: ClientConfig, *, context: ClientContext | None = None) -> None:
        self._config = config
        self._context = context if context is not None else ClientContext(config)
