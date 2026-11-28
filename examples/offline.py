"""Demonstra configuração e validação sem abrir conexões."""

from decimal import Decimal

from ebinex_sdk import Config, Direction, EbinexClient, OrderRequest


def main() -> None:
    client = EbinexClient(config=Config())
    request = OrderRequest(
        symbol="IDXUSDT",
        direction=Direction.CALL,
        investment=Decimal("1.00"),
        timeframe="M1",
    )
    print(f"Ambiente: {client.config.environment.value}")
    print(f"Conectado: {client.connected}")
    print(f"Contrato de ordem válido: {request.symbol} / {request.timeframe}")
    print("Inspeção offline: nenhuma conexão aberta ou ordem enviada.")


if __name__ == "__main__":
    main()
