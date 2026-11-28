# ebinex-sdk

SDK Python assíncrono para autenticação, consultas, streaming e ordens na conta
de desenvolvimento TEST da Ebinex. Requer Python 3.11+.

A distribuição Python é `ebinex-sdk` e a importação é `ebinex_sdk`. O núcleo
usa HTTP e SockJS/STOMP, sem navegador ou servidor HTTP.

## Recursos e limites

| Recurso | Suporte atual |
| --- | --- |
| Sessão | Login, validação TEST, restauração protegida e reconexão supervisionada |
| Contas | Listagem, seleção TEST e saldo com `Decimal` |
| Mercado | Inventário dinâmico e snapshot de suporte (`market.surface()`) por conta, ativo, modalidade e timeframe |
| Candles | Histórico HTTP para `M1`/`M5`/`M15`/`M30`/`H1`/`D1` (`limit` até 2000, com janela opcional `start`/`end`); stream OPTION para `M1`/`M5`/`M15` (`H4` não suportado pelo servidor) |
| Ordens | Execução nativa TEST/OPTION para `M1`/`M5`/`M15`, aceite, liquidação e reconciliação por identidade (`orders.place`, `history`, `get`, `wait`, `reconcile`) |
| Relatórios | Histórico paginado, filtros, estatísticas, receita e composição de candles (`orders.report`, `filters`, `stats`, `revenue`, `composition`) |
| Persistência | Sessão opcional e journal de ordens cifrado, com chave externa e posse exclusiva |

Ordens exigem `enable_test_orders=True`, conta TEST confirmada, prontidão,
deadline e journal protegido. REAL não é suportado para seleção ou execução,
e tentativas ambíguas nunca são reenviadas automaticamente. Perfil, logout
remoto, ticker e livro de ordens levantam `FeatureNotImplementedError`. O SDK
recebe credenciais explicitamente e não carrega `.env` automaticamente.
A [matriz de cobertura](https://github.com/opmonihub/ebinex/blob/main/docs/protocol/coverage.md)
detalha os limites por operação.

## Instalação

```bash
pip install ebinex-sdk
```

Ou com `uv`:

```bash
uv add ebinex-sdk
```

Exemplo rápido offline (sem abrir conexões):

```python
from decimal import Decimal
from ebinex_sdk import Config, Direction, EbinexClient, OrderRequest

client = EbinexClient(config=Config())
request = OrderRequest(
    symbol="IDXUSDT",
    direction=Direction.CALL,
    investment=Decimal("1.00"),
    timeframe="M1",
)
print(client.config.environment.value, client.connected, request.symbol)
```

## Desenvolvimento local

```bash
git clone https://github.com/opmonihub/ebinex.git
cd ebinex
uv sync --locked
uv run --locked python examples/offline.py
```

Para instalar somente a biblioteca a partir de uma cópia local, use
`python -m pip install .`. A resolução de desenvolvimento está fixada em
`uv.lock`.

## Documentação

O [índice da documentação](https://github.com/opmonihub/ebinex/blob/main/docs/README.md)
reúne todos os guias, referências e instruções de validação.

| Preciso de… | Documento |
| --- | --- |
| Começar a usar | [Guia inicial](https://github.com/opmonihub/ebinex/blob/main/docs/getting-started.md) |
| Consultar métodos e modelos | [Referência da API](https://github.com/opmonihub/ebinex/blob/main/docs/api-reference.md) |
| Configurar cliente, prazos e armazenamento | [Configuração](https://github.com/opmonihub/ebinex/blob/main/docs/configuration.md) |
| Enviar e acompanhar uma ordem TEST | [Execução de ordens](https://github.com/opmonihub/ebinex/blob/main/docs/order-execution.md) |
| Configurar chave externa e journal cifrado | [Armazenamento protegido](https://github.com/opmonihub/ebinex/blob/main/docs/protected-storage.md) |
| Investigar uma falha | [Diagnóstico de problemas](https://github.com/opmonihub/ebinex/blob/main/docs/troubleshooting.md) |
| Entender as camadas | [Arquitetura](https://github.com/opmonihub/ebinex/blob/main/docs/architecture.md) |
| Conferir o que foi validado | [Cobertura](https://github.com/opmonihub/ebinex/blob/main/docs/protocol/coverage.md) |
| Contribuir e executar checks | [Guia de contribuição](https://github.com/opmonihub/ebinex/blob/main/CONTRIBUTING.md) |

## Validação técnica

A suíte padrão é offline. Os
[testes de integração](https://github.com/opmonihub/ebinex/blob/main/tests/integration/README.md)
e as [ferramentas manuais](https://github.com/opmonihub/ebinex/blob/main/tools/README.md)
são separados dela e exigem opt-in explícito. Essas observações delimitadas não
estabelecem disponibilidade contínua ou suporte oficial da plataforma.

## Licença

Distribuído sob a licença [MIT](https://github.com/opmonihub/ebinex/blob/main/LICENSE).
