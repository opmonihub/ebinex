# Catálogo do protocolo Ebinex

Este catálogo reúne contratos investigados para a integração futura do SDK.
O runtime continua scaffold: login, consultas, streams e ordens permanecem
pendentes e levantam `FeatureNotImplementedError`. A investigação de navegador
TEST não demonstra funcionamento em Python nem suporte REAL. Nenhum contrato
é declarado pronto para integração nesta entrega.

- [Manifesto JSON](catalog.json) e [JSON Schema gerado](catalog.schema.json).
- [Cobertura de todas as operações públicas](coverage.md), incluindo lacunas.
- [Coleta autorizada e sanitização](capture-workflow.md).
- [Probe de contagens da superfície de operação](operation-surface.md).
- [Evidências documentais](../../tests/fixtures/protocol/README.md).
- [Design e limites da investigação](../../openspec/changes/archive/2026-11-14-catalog-ebinex-protocol/design.md).

## Como ler a evidência

Cada afirmação distingue `observed-traffic` (wire), `observed-ui` (interface),
`public-client`, `synthetic`, `inference` e `unknown`. Observar input ou botão
desabilitado não equivale a observar validação pelo servidor. Fontes mantêm
localizador, método de coleta, horário com fuso e
versão/hash disponível. Quando só o dia é conhecido, `collected_at_precision=day`
indica que a âncora à meia-noite não representa um instante observado. A coleta
ocorreu em 2026-11-13 no fuso `-03:00`; timestamps UTC em 2026-11-14 podem fazer
parte da mesma sessão.

`browser-demo`, `browser-read-only`, `native-read-only`, `source-only` e `offline` delimitam o cenário da fonte.
Uma referência em bundle não comprova que o caminho está ativo no servidor.
Tráfego observado comprova apenas o cenário exercitado. `python_validation`
registra separadamente a validação pelo Python; `validation_status` descreve
`unverified`, `partial` ou `verified`, e `ready_for_integration` não é consequência
automática de nenhum deles. Uma pergunta material sem resolução mantém a
prontidão bloqueada. As perguntas abertas ligam a lacuna aos contratos afetados e
ao critério necessário para resolvê-la.

Cada fonte também declara `environments` (TEST/REAL) e `modes` (modalidades
efetivamente evidenciadas); lista vazia significa escopo desconhecido, sem
presumir ambos os ambientes ou todos os modos. A prontidão exige afirmações
`observed-traffic` na camada `wire`, ligadas a fontes que cubram os ambientes e
modos declarados pela entrada. Evidência TEST/OPTION não estabelece prontidão REAL
ou de retrações. Esses metadados delimitam a fonte; as seis dimensões de
`sdk_coverage` enumeram TEST/REAL × três modos para registrar cobertura ou lacunas
da API, sem ampliar a evidência existente.

`scope_evidenced=false` mantém explícito que o escopo ainda não foi evidenciado,
mesmo quando o contrato lista o ambiente e as modalidades a investigar. Referências
somente no cliente público, com escopo de fonte desconhecido, não comprovam esse
escopo nem alteram a prontidão.

As evidências são projeções sanitizadas, sem retenção de payload completo,
credenciais, tokens, cookies, IDs originais, email/IP, extratos ou prova de
interação. Aliases preservam relações dentro de cada coleta. Esses arquivos
documentam a observação e não são frames brutos que validam automaticamente um
parser. Exemplos sintéticos têm classificação própria e não provam tráfego.

## Escopo e conclusões limitadas

HTTP usa a origem observada `https://api.ebinex.com`. A identidade de cada
contrato combina origem, verbo, caminho parametrizado e escopo de conta; variantes
de query/corpo pertencem ao contrato. Não existem evidências suficientes para
inventar endpoints de logout, seleção de conta ou lookup individual de ordem.
Rotas de navegação e famílias fora do escopo têm classificação explícita.

SockJS tem base `https://ws.ebinex.com/ws`; negociação `/info`, transporte e
fallbacks continuam incompletos. Não construir um URL WebSocket apenas trocando
o esquema dessa base. STOMP distingue comando, direção, template de destino e
escopo. SUBSCRIBE e SEND no mesmo destino são interações diferentes. Headers
escapam dois-pontos como `\c`, decodificados antes de parametrizar destinos.

Mensagens observadas usam envelope `data.event`/`data.payload`; `trade` foi visto
no gráfico, enquanto `ticker`, `candles_history`, `broker_server_time` e
`user_balance` foram vistos no canal `/user/topic/TEST`. A confirmação de execução
observada tem objeto de ordem no topo. `book_order` não é confirmação de ordem
própria. As inscrições de gráfico/livro, conta, notificações, execute e
order-ready foram observadas em TEST; resume-ready continua referência estática.
O cliente legado cita heartbeat de 1 s; o provider ativo configura 5 s. Os
valores efetivamente negociados não foram retidos.

Transporte, STOMP, canal de ordens e gráfico têm prontidão separada. No Paseo,
socket/canal estavam prontos com iframe vazio; no Chrome o gráfico carregou e
atingiu `HEALTHY`. A troca para TEST alterou `accountSessionGeneration` local de
0 para 1. O nome `x-account-session-generation` foi observado nas inscrições STOMP
de conta TEST, notificações e execute, inclusive após reconexão; seu valor no
wire não foi retido. Esse nome e o header HTTP `accountId` não demonstram
validação da geração ou rejeição de eventos atrasados pelo servidor.

Ativos elegíveis exigem mercado OPEN, configuração do modo presente e ACTIVE.
A fotografia de 37 ativos tinha nove elegíveis OPTION; BTCUSDX estava ativo,
enquanto BTCUSDT estava OPEN sem modo ativo. Configuração ausente não implica
elegibilidade. M1/M5/M15 configurados não comprovam execução nessas resoluções.

As três ordens observadas foram TEST/OPTION/M1, em BTCUSDX e IDXUSDT, com direções
BULL/BEAR e PENDING → OPEN → WIN/LOSE. Publicação, aceitação, ID da corretora,
entrada agendada, liquidação e reconciliação são fases distintas. O suporte
nativo para `interactionProof` e a reconciliação de envio ambíguo permanecem
bloqueadores; não há presunção de idempotência ou repetição automática.

A UI recusou os textos decimais `1.5`, `2.5`, `1,5` e `2.0`, mantendo o inteiro
anterior. Nenhum decimal foi enviado. Os investimentos inteiros saíram como
string e voltaram como número. O bloqueio OPTION de 5 s usa relógio sincronizado;
cinco ciclos M1 foram observados, sem envio no intervalo bloqueado. Servidor,
M5/M15, retrações e REAL seguem sem validação para essas regras. O SDK conserva
`Decimal`; horário agendado da corretora não é substituído pela chegada do evento.

## Estrutura do manifesto

O manifesto usa `schema_version="1.0"`. Os
[modelos Pydantic](../../tools/protocol_catalog_models.py) são a única
definição do contrato estrutural; deles é gerado `catalog.schema.json`. Campos
desconhecidos e enums inválidos são rejeitados. O catálogo fica fora de
`src/ebinex_sdk/` e não adiciona dependência de navegador ao runtime.

| Campo raiz | Conteúdo |
| --- | --- |
| `schema_version` | Versão exata do formato do manifesto. |
| `sources` | ID, localizador, coleta, precisão, método, versão/hash disponíveis, tipo, escopo, `environments`, `modes` e `fixture_path` anulável. |
| `http_contracts` | Origem, verbo, caminho, autenticação, parâmetros e contrato comum. |
| `realtime_contracts` | Base, camada SockJS/STOMP, comando, direção, destino, parâmetros e envelope. |
| `application_events` | Nome do evento, IDs dos canais e seu envelope. |
| `business_rules` | Contexto de conta, ciclo de vida, lacunas e regras de UI/agendamento. |
| `asset_observations` | Símbolo, mercado, modo/status, elegibilidade, tempos, payout e regra de doji observados. |
| `sdk_coverage` | Operação atual, IDs ou lacuna, com dimensões TEST/REAL e modos. |
| `open_questions` | ID, pergunta, contratos afetados, critério de resolução e se bloqueia prontidão. |
| `adjacent_features` | Famílias `out-of-scope`, rotas de UI `navigation` e `alternative-path`. |

O contrato comum contém `id`, `purpose`, `account_scope`, `modes`, `assertions`,
`schemas`, `side_effects`, `correlation`, `unresolved`, `conflicts`,
`validation_status`, `python_validation`, `scope_evidenced` e
`ready_for_integration`. Cada afirmação tem `topic`, `statement`, `provenance`,
`source_ids` e `validation_layer` (`wire`, `ui`, `client`, `inference`, `unknown`).
Conflitos materiais conservam fontes e resolução ausente até haver evidência.
Esquemas de entrada/saída/erro ficam por interação em `schemas`; entradas HTTP
também separam os parâmetros de query/header/body em `parameters`.

Os arquivos de evidência seguem `ProjectionFixture`: `scenario`, `source_ids`,
`collected_at`, `collected_at_precision`, `provenance`, `transformations`,
`documentary_only=true` e `projection`. O mesmo modelo valida essas projeções.
IDs estáveis ligam as coleções; nomes de arquivo e aliases não substituem
proveniência. Não preencher ausência de evidência com estrutura presumida só para
tornar o arquivo válido. Consulte o schema para os campos/enums completos e o
manifesto entregue como exemplo válido integral.

## Validação offline

Executar na raiz com a resolução de `uv.lock`, após `uv sync`:

```powershell
uv run python -m tools.validate_protocol_catalog
uv run python -m tools.validate_protocol_catalog --check-schema
uv run pytest tests/unit/test_protocol_catalog.py
```

O primeiro comando valida a estrutura e as referências, unicidade e identidade
normalizada, confinamento de fixtures, proveniência, sanitização, cobertura AST
e consistência de prontidão. `--check-schema` compara o schema salvo com o gerado.
Essas verificações não acessam rede, navegador nem credenciais e não executam
ordens. Saída zero significa que o catálogo está coerente, inclusive com lacunas
honestas; não significa que os serviços do SDK funcionam.

Após alterar os modelos, regenerar e conferir:

```powershell
uv run python -m tools.validate_protocol_catalog --write-schema
uv run python -m tools.validate_protocol_catalog --check-schema
```

Uma segunda regeneração deve preservar o mesmo arquivo. O schema é um artefato
gerado, e não deve ser editado independentemente dos modelos.

Exigir prontidão para um contrato específico é uma verificação separada:

```powershell
uv run python -m tools.validate_protocol_catalog --require-ready stomp-execute-send
```

Neste catálogo, esse comando deve terminar com código 1: o envio nativo de ordem
continua bloqueado. `--require-ready` pode ser repetido para exigir vários IDs.
Os erros identificam apenas IDs/caminhos seguros, sem imprimir dados rejeitados.
Uma fixture ausente não provoca coleta ao vivo como compensação.

Saídas verificadas sobre o catálogo entregue, na raiz do repositório:

| Comando (após `uv run python -m tools.validate_protocol_catalog`) | Saída | Código |
| --- | --- | --- |
| Sem argumento | `catalog: valid (offline documentary validation; integration readiness is separate)` | 0 |
| `--check-schema` | `schema: current` | 0 |
| `--require-ready stomp-execute-send` | `require_ready[0]: not-ready` | 1, esperado |

A falha de prontidão é o resultado esperado para o envio nativo ainda bloqueado,
mesmo com a validação estrutural aprovada.

## Distribuição de fontes

O sdist inclui este catálogo, fixtures, ferramentas e os artefatos `openspec/`
referenciados pela documentação, preservando os links relativos para o design da
investigação. Inclui também `uv.lock` e `AGENTS.md` para reproduzir os comandos e
as convenções de validação na raiz extraída. Ambientes locais, caches, sessões e
distribuições geradas ficam fora da seleção de arquivos.

A conferência desta entrega construiu o sdist com `uv build --sdist --offline`
em diretório temporário e verificou no tar os destinos de todos os links Markdown
relativos e das fixtures referenciadas pelo manifesto. Essa inspeção do artefato
complementa a validação offline do catálogo.

## Próximas mudanças

A [cobertura](coverage.md) distingue implementação, evidência nativa e lacunas.
Consultas TEST, stream M1 e homologacao publica limitada estao implementados; REAL, retracoes e demais lacunas permanecem no roadmap. A atualizacao nao arquiva automaticamente a mudança OpenSpec.

## Atualização contínua de 2026-11-14

A fotografia nova preserva os 37 símbolos e seis elegíveis OPTION/M1. Payout,
doji e elegibilidade são temporais. O [resumo do design](../../tests/fixtures/protocol/continuous-session-design-summary.json)
permanece evidência indireta onde as projeções originais não estavam disponíveis.
O catálogo separa `open_questions.scopes` e `sdk_coverage.scoped_gaps` para
TEST/OPTION/M1, M5/M15, retrações e REAL, sem retirar as seis dimensões anteriores.

Duas operações adicionais de UI, de 1 cada em BTCUSDX e ETHUSDX, foram aceitas
PENDING, abertas na mesma vela e liquidadas LOSE. Só depois ocorreu fechamento
limpo e reconexão. São [projeções documentais](../../tests/fixtures/protocol/apply-demo-reconnect.json),
sem prova extraída, frames brutos, ordens Python ou garantia de retry.

Marcos nativos são independentes: autenticação/identidade/TEST, autorização de
ordem e reconciliação. O primeiro tem consultas pontuais; autorização permanece
bloqueada. Providers injetáveis, provas de navegador e coleta UI não encerram
homologação de ordens. Os [codecs](framing.md) usam fixtures sintéticas próprias.

A [consulta de histórico e candles](native-history-market-report.json) confirmou
filtros explícitos e páginas de dois registros. Candles limit=2 vieram esparsos
em BTCUSDX e ETHUSDX; não generalizar a amostra anterior CRXUSDT nem preencher
lacunas silenciosamente. Disponibilidade contínua por 60 minutos, renovação
natural e cenário Linux continuam etapas separadas.

O [probe nativo da fachada](native-sdk-session-report.json) confirmou conexão
em 1299 ms, recuperação em 1206 ms e restart protegido sem credenciais em
1198 ms, além de histórico e candles via serviços finais. Esses tempos são
amostras pontuais, sem promessa de latência. Foram observados seis segundos
após recuperação; não equivalem a homologação contínua de 60 minutos.

O [diagnóstico comparativo](comparative-diagnosis.md) registra a inspeção dos
projetos públicos ebinexpy/bexa e a comparação de acesso público em Brave,
HTTPX e urllib. Código histórico, testes falsos e presença de uma suíte demo
não equivalem a homologação atual de ordens.
