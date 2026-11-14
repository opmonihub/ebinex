"""Hierarquia pública de erros da biblioteca."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ebinex_sdk.models.order import Order


class EbinexError(Exception):
    """Erro de domínio do SDK."""


class FeatureNotImplementedError(EbinexError, NotImplementedError):
    """O contrato existe no scaffold, mas a integração ainda não foi implementada."""

    def __init__(self, feature: str) -> None:
        self.feature = feature
        super().__init__(f"{feature}: integração ainda não implementada neste scaffold.")


class AuthenticationError(EbinexError):
    """Falha de autenticação ou credenciais ausentes."""


class TransportError(EbinexError):
    """Falha de transporte HTTP ou WebSocket."""


class UnsupportedMarketError(TransportError):
    """A modalidade ou timeframe não possui contrato de mercado ativo e verificado."""


class OrderError(EbinexError):
    """Falha no ciclo de vida de uma ordem."""


class OrderSubmissionUnknownError(OrderError):
    """Não foi possível determinar se a corretora aceitou uma ordem enviada."""


class OrderDeadlineError(OrderError):
    """A janela de envio local terminou; não reagendar para outra vela."""


class OrderConflictError(OrderError):
    """Identidade de sinal já associada a uma intenção diferente."""


class StorageError(EbinexError):
    """O armazenamento protegido não está disponível ou não é confiável."""

    def __init__(
        self,
        message: str = "Protected storage operation failed",
        *,
        reason: str = "unclassified",
        native_code: int | None = None,
        native_code_domain: str | None = None,
    ) -> None:
        self.reason = reason
        self.native_code = native_code
        self.native_code_domain = native_code_domain
        super().__init__(message)


class StorageBusyError(StorageError):
    """Outro processo é proprietário do armazenamento."""


class InterventionRequiredError(AuthenticationError):
    """É necessária intervenção explícita, por exemplo CAPTCHA ou 2FA."""


class OrderScheduleMismatchError(OrderError):
    """A ordem existe, mas a agenda aceita diverge do alvo pretendido."""

    def __init__(self, order: "Order") -> None:
        self.order = order
        super().__init__(
            "Accepted order schedule differs from the intended target; retry forbidden."
        )


class OrderScheduleUnverifiedError(OrderError):
    """A ordem existe, mas o horário autoritativo ainda não foi comprovado."""

    def __init__(self, order: "Order") -> None:
        self.order = order
        super().__init__("Accepted order schedule is unverified; retry forbidden.")
