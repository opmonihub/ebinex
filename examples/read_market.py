"""Consultas TEST com opt-in explícito; nunca envia ordens nem lê arquivos .env."""

import argparse
import asyncio
import os

from pydantic import SecretStr

from ebinex_sdk import (
    AccountEnvironment,
    ClientConfig,
    Credentials,
    EbinexClient,
    EbinexError,
)


async def main(*, live_read_only: bool = False) -> None:
    if not live_read_only:
        print("Sem acesso à rede. Use --live-read-only para consultas reais na conta TEST.")
        return
    email = os.environ.get("EBINEX_EMAIL")
    password = os.environ.get("EBINEX_PASSWORD")
    if not email or not password:
        print("Defina EBINEX_EMAIL e EBINEX_PASSWORD no ambiente do processo.")
        return
    if os.environ.get("EBINEX_ENVIRONMENT", "TEST") != "TEST":
        print("Este exemplo permite somente TEST.")
        return

    credentials = Credentials(email=email, password=SecretStr(password))
    config = ClientConfig(
        environment=AccountEnvironment.TEST,
        request_timeout=10.0,
        connection_timeout=15.0,
    )
    client = EbinexClient(credentials=credentials, config=config)
    try:
        async with asyncio.timeout(45):
            await client.connect()
            assets = await client.market.list_assets(mode="OPTION", timeframe="M1")
            surface = await client.market.operation_surface()
            print(f"Ativos elegíveis OPTION/M1: {len(assets)}")
            print(
                f"Ambientes observados: {sorted({a.environment.value for a in surface.accounts})}"
            )
            print(f"Geração da superfície: {surface.generation}")
            print(f"STOMP conectado: {client.is_connected}")
            print(f"Ordens prontas: {client.readiness.orders_ready}")
    except TimeoutError:
        print("O prazo de consulta terminou.")
    except EbinexError:
        print(
            "A consulta não foi concluída; verifique configuração, acesso e contratos suportados."
        )
    finally:
        try:
            async with asyncio.timeout(15):
                await client.disconnect()
        except TimeoutError:
            print("O prazo de espera pela limpeza terminou.")
        except EbinexError:
            print("A limpeza encontrou uma falha de recurso.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live-read-only", action="store_true", help="Autoriza consultas reais TEST"
    )
    args = parser.parse_args()
    asyncio.run(main(live_read_only=args.live_read_only))
