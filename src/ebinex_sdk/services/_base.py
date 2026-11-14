from ebinex_sdk.config import ClientConfig


class Service:
    def __init__(self, config: ClientConfig) -> None:
        self._config = config
