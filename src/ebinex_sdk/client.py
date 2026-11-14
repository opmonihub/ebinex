from types import TracebackType
from typing import Self

from ebinex_sdk.config import ClientConfig, Credentials
from ebinex_sdk.exceptions import AuthenticationError, FeatureNotImplementedError
from ebinex_sdk.models import Session
from ebinex_sdk.services import AccountService, AuthService, MarketService, OrderService


class EbinexClient:
    """Fachada inicial. A integração da conexão ainda está pendente."""

    def __init__(
        self, credentials: Credentials | None = None, config: ClientConfig | None = None
    ) -> None:
        self.config = config if config is not None else ClientConfig()
        self._credentials = credentials
        self._session: Session | None = None
        self.auth = AuthService(self.config)
        self.accounts = AccountService(self.config)
        self.market = MarketService(self.config)
        self.orders = OrderService(self.config)

    @property
    def is_connected(self) -> bool:
        return self._session is not None

    async def connect(self) -> None:
        if self._credentials is None:
            raise AuthenticationError("Forneça Credentials para conectar à Ebinex.")
        await self.auth.login(self._credentials)
        # Apenas autenticar não comprova que a sessão em tempo real está pronta.
        raise FeatureNotImplementedError("client.connect")

    async def disconnect(self) -> None:
        # Nenhum transporte é aberto pelo scaffold.
        self._session = None

    async def __aenter__(self) -> Self:
        try:
            await self.connect()
        except BaseException:
            await self.disconnect()
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.disconnect()
