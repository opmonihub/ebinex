# Superfície de operação

`await client.market.operation_surface()` retorna `OperationSurface`, um snapshot
imutável de contas, ativos, modalidades e timeframes. Exige sessão e conta TEST
confirmadas. Não envia ordens, não troca conta e não inclui IDs privados.

| Campo | Significado |
| --- | --- |
| `environment`, `generation` | Contexto TEST e geração que sustentaram as leituras. Respostas de uma geração substituída são recusadas. |
| `observed_at`, `expires_at` | Horário UTC da projeção e vencimento calculado pelo TTL restante do inventário. Não é snapshot atômico do servidor. |
| `provenance`, `sources` | Respostas HTTP de `/users/listAccounts` e `/orders/availableSymbols`; não são referências estáticas de bundle. |
| `accounts` | Ambiente, alias ordinal, seleção atual e possibilidade de seleção TEST. REAL é visível, mas não selecionável para execução. |
| `assets` | Símbolo público, status do mercado e todas as configurações de modalidade presentes, inclusive INACTIVE. |
| `timeframes` | Configurações observadas com `query_supported`, `stream_supported` e `execution_supported` separados. |
| `orders_ready` | Prontidão efetiva atual, incluindo opt-in, sessão, TEST, transporte, relógio e journal. Não decorre de uma configuração ACTIVE. |

Aliases como `account-test-1` têm escopo no snapshot e dependem da ordem da
resposta. Não são identidades persistentes nem argumentos para `accounts.select`.
Consumidores que selecionam uma conta usam a identidade obtida de `accounts.list`
sem registrá-la em logs. A troca TEST incrementa a geração, revalida o journal de
destino e invalida prontidão. Tentativas ativas ou não resolvidas no journal da
conta anterior bloqueiam a troca; arquivos antigos são preservados.
Após iniciada a gravação protegida, um cancelamento espera o commit inteiro e
então propaga `CancelledError`; a conta pode já ter mudado, com memória e disco
coerentes. Se a sessão ou geração mudar durante a gravação, a seleção falha,
invalida autenticação local/persistida e exige autenticação explícita novamente,
sem remover journals.

Consultas e streams OPTION M1/M5/M15 são suportados nos limites documentados em
[candles](../market-candles.md). M5/M15 exigem configuração OPEN/ACTIVE atual para
o ativo. Execução permanece TEST/OPTION/M1. H1/D1, retrações e modalidades sem
contrato retornam `UnsupportedMarketError`, subclasse de `TransportError`, nas
APIs de candles. `get_timeframes` também recusa uma modalidade ausente ou inativa,
em vez de retornar uma tupla vazia; `list_assets` continua permitindo filtros que
não encontram ativos.

O [exemplo de leitura](../../examples/read_market.py) mostra a projeção com opt-in
explícito. Sem `--live-read-only`, ele permanece offline e não consulta credenciais.

## Probe de contagens

O [probe](../../tools/native_operation_surface_probe.py) coleta contagens de
contas de negociação por ambiente e configurações de ativos por modalidade,
status e timeframe. Requer uma conta TEST confirmada pelo servidor. Contas REAL
entram somente na contagem; contas auxiliares SPOT não entram nessa projeção.

A execução é manual, com credenciais fornecidas em prompts ocultos:

```powershell
uv run python tools/native_operation_surface_probe.py --live-read-only --report surface.json
```

Sem `--live-read-only`, o comando encerra antes de pedir credenciais ou criar o
relatório. Não lê `.env`, não persiste autenticação, não abre WebSocket nem envia
ordens. Falhas e cancelamentos fecham os transportes e não geram relatório parcial.

O JSON contém horário UTC com fuso, fontes HTTP, escopo TEST e contagens. Não
inclui símbolos individuais, IDs, rótulos privados, saldos, payouts ou tokens.
`configured_asset_count` conta configurações presentes; `open_active_asset_count`
exige simultaneamente mercado OPEN, modalidade ACTIVE e timeframe configurado.
Uma configuração inativa continua representada sem se tornar elegível.

`evidence_kind=native-response` identifica a execução com o transporte padrão.
Um transporte injetado para testes produz `evidence_kind=synthetic`. A suíte padrão
é offline; suas respostas sintéticas não são evidência nativa. O horário do
relatório marca a projeção final das leituras, não uma fotografia atômica do servidor.

Contagens de configuração não comprovam consultas, streams ou execução em novos
timeframes.

## Captura estrutural opcional

Para consultar também `/parameters` e `/report/operationFilters` na mesma sessão
TEST, use a opção adicional:

```powershell
uv run python tools/native_operation_surface_probe.py --live-read-only --include-platform-shapes --report surface.json
```

`platform_shapes` mantém origem HTTP, escopo, natureza da evidência, tipos e
contagens. Descarta todos os nomes de campos e valores, inclusive chaves de
parâmetros. A projeção inspeciona até 100 elementos por coleção e quatro níveis
aninhados, marcando `truncated` quando limita a inspeção. Campos e significados
ficam `resolution=unresolved`; o relatório não é um contrato completo de parser.
Referências de bundle no catálogo continuam sendo evidência estática independente.

O [relatório nativo](native-operation-surface-report.json), de 2026-11-14,
registrou uma conta REAL e uma TEST, 37 ativos, seis OPTION ativos e três ativos
com M5/M15 ativos. As retrações estavam inativas. `/parameters` retornou 19 registros;
`/report/operationFilters` retornou quatro campos com arrays. Nomes e significados
não foram retidos ou inferidos. A [fixture documental](../../tests/fixtures/protocol/native-operation-surface-projection.json)
conserva proveniência e transformações; não é fixture de parser nem autorização
para execução. A coleta usou credenciais fornecidas explicitamente pelo operador;
o SDK e o CLI do probe continuam sem carregar `.env` automaticamente.

## Resultado da investigação de H1/D1 e filtros

H1/D1 ficam explicitamente sem suporte no SDK: não constaram na configuração
nativa capturada e nenhuma resposta/evento nativo sustenta esses timeframes.
Branches de worker em bundles continuam referências estáticas, sem autorização
de consulta, stream ou execução. Isso não prova ausência de um contrato oculto
no servidor; registra o limite verificado deste cliente.

## Evidência de ordens M5/M15 e horários

Foram enviadas duas operações normais pelo navegador em TEST/CRXUSDT/OPTION/CALL,
uma M5 e uma M15, valor 1 cada. Os relatórios separados
[M5](browser-option-m5-order-report.json) e [M15](browser-option-m15-order-report.json)
retêm payload projetado, tipos observados, preflight, aceite, resultado e
correlação histórica. IDs são aliases; provas e fingerprints estão redigidos.
Essas operações usam o contrato de autorização do navegador. A omissão de
`interactionProof` pelo Python ainda não foi homologada nesses timeframes;
`orders.place` e o builder de publicação continuam restritos a M1.

| Timeframe | Entrada UTC | Encerramento UTC | São Paulo em 14/11/2026 |
| --- | --- | --- | --- |
| M5 | 15:35 | 15:40 | 12:35–12:40, UTC−03:00 |
| M15 | 15:45 | 16:00 | 12:45–13:00, UTC−03:00 |

O instante de clique/envio é distinto da entrada aceita. O servidor determina
a agenda. A interface pode apresentar o mesmo instante em outro fuso. A imagem
do relógio local não mede desvio: a comparação exige amostras simultâneas com
RTT e incerteza. O SDK mantém datas com fuso em UTC e calcula o alvo a partir
de amostras recentes do servidor. O deadline usa tempo monotônico após fixar o
alvo; uma mudança no relógio local não amplia sua janela. Se a incerteza atravessa
a virada, o cálculo recusa o alvo. M5/M15 alinham em múltiplos de 5/15 minutos;
isso não autoriza sua publicação pelo runtime.

O [diagnóstico manual](../../tools/native_demo_order_probe.py) aceita apenas
BTCUSDX/M1 ou CRXUSDT/M5/M15, OPTION/CALL, TEST, investimento 1 e quantidade 1
por invocação. Requer opt-ins explícitos, inclusive contrato não verificado,
e prompts ocultos; não carrega `.env`. `--preview` produz o escopo sem abrir
transporte, pedir credenciais ou criar armazenamento. Exemplo somente offline:

```powershell
uv run python tools/native_demo_order_probe.py --preview --live-demo-order --allow-unverified-order-contract --environment TEST --symbol CRXUSDT --mode OPTION --timeframe M5 --investment 1 --max-orders 1 --data-directory private-m5 --key-file private-m5.key --report preview-m5.json
```

M15 usa `--timeframe M15` e caminhos próprios. Nenhum desses diagnósticos nativos
novos foi executado nesta coleta. A autorização das duas operações de navegador
foi consumida; executar um diagnóstico é uma nova ação explícita. O journal
protegido impede repetir uma tentativa, inclusive após cancelamento, falha,
restart ou resultado UNKNOWN. Não remova seu armazenamento para repetir a ordem.
O preflight revalida TEST, sessão, geração, transporte, inventário atual,
saldo, preço e deadline antes de bytes. REAL, funding, depósitos, saques, KYC,
retrações e retries automáticos não fazem parte do diagnóstico.

`GET /report/operationFilters` tem resposta nativa confirmada no contexto TEST
desta coleta. Seu significado funcional, nomes de campos e uso como filtros
permanecem não resolvidos, sem promoção a uma API pública de filtros ou a
prontidão de execução. H1/D1 e filtros não foram inferidos um a partir do outro.
