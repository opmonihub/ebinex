# Ebinex

SDK Python assíncrono para autenticação, consultas, streaming e ordens na conta
de desenvolvimento TEST da Ebinex. Requer Python 3.11+.

O projeto se chama **ebinex**; a distribuição Python é `ebinex-sdk` e a importação
é `ebinex_sdk`. O núcleo usa HTTP e SockJS/STOMP, sem navegador ou servidor HTTP.

## Recursos e limites

| Recurso | Suporte atual |
| --- | --- |
| Sessão | Login, validação TEST, restauração protegida e reconexão supervisionada |
| Contas | Listagem, seleção TEST e saldo com `Decimal` |
| Mercado | Inventário dinâmico e descoberta por ativo, modalidade e timeframe |
| Candles | Histórico e stream OPTION M1/M5/M15; M5/M15 exigem configuração ativa |
| Ordens | Execução nativa TEST/OPTION/M1, aceite, liquidação e reconciliação por identidade |
| Persistência | Sessão opcional e journal de ordens cifrado, com chave externa e posse exclusiva |

Ordens exigem `enable_test_orders=True`, conta TEST confirmada, prontidão, prazo e
journal protegido. REAL não é suportado para seleção ou execução. Perfil, logout
remoto, ticker e livro de ordens levantam `FeatureNotImplementedError`.
A [matriz de cobertura](docs/protocol/coverage.md) detalha os limites por operação.

## Instalação e primeira execução

Para desenvolver a partir do repositório:

```powershell
git clone https://github.com/felipygs/ebinex.git
cd ebinex
uv sync --locked
uv run --locked python examples/inspect_scaffold.py
```

O exemplo acima é offline. Para instalar somente a biblioteca a partir de uma
cópia local, use `python -m pip install .`. A resolução de desenvolvimento está
fixada em `uv.lock`.

O [guia inicial](docs/getting-started.md) explica a conexão, as consultas TEST e
o encerramento do cliente. O SDK recebe credenciais explicitamente e não carrega
`.env` automaticamente. Consultas reais e diagnósticos manuais têm opt-ins próprios.

## Documentação

O [índice da documentação](docs/README.md) reúne todos os guias, referências e
instruções de validação.

| Preciso de… | Documento |
| --- | --- |
| Começar a usar | [Guia inicial](docs/getting-started.md) |
| Consultar métodos e modelos | [Referência da API](docs/api-reference.md) |
| Configurar cliente, prazos e armazenamento | [Configuração](docs/configuration.md) |
| Enviar e acompanhar uma ordem TEST | [Execução de ordens](docs/order-execution.md) |
| Investigar uma falha | [Diagnóstico de problemas](docs/troubleshooting.md) |
| Entender as camadas | [Arquitetura](docs/architecture.md) |
| Conferir o que foi validado | [Cobertura](docs/protocol/coverage.md) |
| Contribuir e executar checks | [Guia de contribuição](CONTRIBUTING.md) |

## Validação técnica

A suíte padrão é offline. Os [testes de integração](tests/integration/README.md)
e as [ferramentas manuais](tools/README.md) são separados dela.

A homologação limitada da API pública confirmou duas ordens TEST independentes.
Na investigação posterior de carga, **50 tentativas produziram 31 confirmações
terminais e 19 UNKNOWN**. Após a correção da fila, 25/25 foram confirmadas; as
últimas 15 concluíram sem erros técnicos. O critério original de 50 confirmações
sem falhas não foi atingido. O [diagnóstico](docs/troubleshooting.md#problemas-conhecidos)
resume as correções e a falha de armazenamento cuja causa segue aberta.

Essas observações delimitadas não estabelecem disponibilidade contínua ou suporte
oficial da plataforma. Uma tentativa ambígua nunca é reenviada automaticamente.
