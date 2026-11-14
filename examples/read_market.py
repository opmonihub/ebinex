"""Contrato de uso futuro; não funciona contra a corretora neste scaffold."""

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv

from ebinex_sdk import (
    AccountEnvironment,
    ClientConfig,
    Credentials,
    EbinexClient,
    FeatureNotImplementedError,
)


async def main() -> None:
    email = os.environ.get("EBINEX_EMAIL")
    password = os.environ.get("EBINEX_PASSWORD")
    if not email or not password:
        print("Defina EBINEX_EMAIL e EBINEX_PASSWORD no ambiente para este exemplo.")
        return

    credentials = Credentials(email=email, password=password)
    config = ClientConfig(
        environment=AccountEnvironment(os.environ.get("EBINEX_ENVIRONMENT", "TEST"))
    )
    try:
        async with EbinexClient(credentials=credentials, config=config) as client:
            for asset in await client.market.list_assets():
                print(asset.symbol, asset.market_status, asset.modes)
    except FeatureNotImplementedError as exc:
        print(f"Scaffold: {exc}")


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    asyncio.run(main())
