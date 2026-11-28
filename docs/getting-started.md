# Guia inicial

[Índice](README.md) · [API](api-reference.md) · [Configuração](configuration.md)

## Preparar o ambiente

Use Python 3.11+ e `uv` na raiz do repositório:

```powershell
uv sync --locked
uv run --locked python examples/offline.py
```

`uv sync` cria `.venv` e instala o pacote local com as dependências de
desenvolvimento de `uv.lock`. O exemplo inspeciona modelos sem abrir rede ou ler
credenciais. Para consumir somente a biblioteca a partir da pasta local:

```powershell
python -m pip install .
```

## Conectar e consultar TEST

O código abaixo é um exemplo completo para execução manual em um terminal com
entrada oculta. Ele faz acesso real à rede e não envia ordens. Email e senha
são fornecidos pelo operador; nenhum arquivo `.env` é lido.

```python
import asyncio
import warnings
from getpass import GetPassWarning, getpass

from pydantic import SecretStr

from ebinex_sdk import Environment, Config, Credentials, EbinexClient


async def main() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        email = getpass("Email: ")
        password = SecretStr(getpass("Senha: "))

    client = EbinexClient(
        credentials=Credentials(email=email, password=password),
        config=Config(
            environment=Environment.TEST,
            request_timeout=10,
            connection_timeout=15,
        ),
    )
    try:
        async with asyncio.timeout(45):
            await client.connect()
            assets = await client.market.assets(mode="OPTION", timeframe="M1")
            print(f"Ativos elegíveis: {len(assets)}")
            print(f"STOMP conectado: {client.connected}")
            print(f"Pronto para ordens: {client.readiness.orders_ready}")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
```

`orders_ready=False` é esperado neste exemplo: o opt-in de ordens e o journal
não foram configurados. `is_connected` informa STOMP estabelecido; `readiness`
discrimina os requisitos da sessão. Também é possível usar
`async with EbinexClient(...) as client` para conectar e encerrar pelo contexto.
Depois de `disconnect()`, crie outra instância para uma nova sessão.

O [exemplo mantido de leitura](../examples/market.py) oferece outra entrada:

```powershell
uv run --locked python examples/market.py
```

Sem flags, permanece offline. Para executar suas consultas reais, forneça
`EBINEX_EMAIL` e `EBINEX_PASSWORD` explicitamente no ambiente do processo e use
`--live-read-only`. Esse comportamento pertence ao exemplo; o cliente da
biblioteca não consulta variáveis de ambiente automaticamente.

## Escolher a próxima consulta

| Objetivo | Chamada e referência |
| --- | --- |
| Descobrir ativos elegíveis | `market.assets(mode="OPTION", timeframe="M1")` |
| Inspecionar todas as configurações | `market.surface()` |
| Consultar saldo TEST | `accounts.balance()`; o retorno contém dados privados |
| Ler candles | `market.candles(...)`; [limites e lacunas](api-reference.md#limites-de-candles) |
| Receber atualizações | `market.stream(...)`; feche o iterador ao interromper o consumo |
| Consultar ordens existentes | `orders.history(symbols=("BTCUSDX",))`; [histórico](api-reference.md#histórico-e-reconciliação) |

Para consultas HTTP sem iniciar realtime, use
`await client.auth.ensure(credentials)` e encerre com `disconnect()`.
Ausência num recorte de histórico não prova ausência de envio.

## Preparar execução TEST

Leia o [contrato de execução](order-execution.md) antes de habilitar ordens.
Ele exige conta TEST validada no servidor, `enable_test_orders=True`,
[journal protegido](protected-storage.md), prontidão e uma próxima vela (M1/M5/M15)
fixada pelo relógio sincronizado. Persistir autenticação é opcional e separado
de persistir tentativas.

`orders.place()` retorna aceite; `orders.wait()` acompanha liquidação.
Timeout após dispatch pode preservar UNKNOWN. Mantenha a identidade original e
reconcilie; nunca substitua a tentativa por outro sinal para reenviá-la.

Os [diagnósticos manuais](../tools/README.md) possuem limites e opt-ins próprios.
