"""Demonstra configuração e validação sem abrir conexões."""

from decimal import Decimal

from ebinex_sdk import ClientConfig, Direction, EbinexClient, OrderRequest


def main() -> None:
    client = EbinexClient(config=ClientConfig())
    request = OrderRequest(
        symbol="IDXUSDT",
        direction=Direction.CALL,
        investment=Decimal("1.00"),
        timeframe="M1",
    )
    print(f"Ambiente: {client.config.environment.value}")
    print(f"Conectado: {client.is_connected}")
    print(f"Contrato de ordem válido: {request.symbol} / {request.timeframe}")
    print("Scaffold offline: integração com a Ebinex ainda não implementada.")


if __name__ == "__main__":
    main()
