"""Hierarquia pública de erros da biblioteca."""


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


class OrderError(EbinexError):
    """Falha no ciclo de vida de uma ordem."""


class OrderSubmissionUnknownError(OrderError):
    """Não foi possível determinar se a corretora aceitou uma ordem enviada."""
