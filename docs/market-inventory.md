# Inventário de ativos

`MarketService` consulta `GET /orders/availableSymbols` no transporte HTTP
compartilhado. A chamada exige sessão válida e conta TEST confirmada no contexto;
envia Authorization e accountId somente nessa requisição. A biblioteca não usa
uma lista fixa de símbolos elegíveis.

- `list_assets()` seleciona ativos OPEN com OPTION ACTIVE.
- `list_assets(mode="RETRACTION_DURATION")` seleciona pelo modo informado.
- `list_assets(timeframe="M1")` acrescenta a presença do timeframe configurado.
- `list_assets(mode=None)` retorna o inventário completo, incluindo ativos CLOSED
  e modalidades INACTIVE. O filtro de timeframe exige um modo explícito.
- `get_asset(symbol)` faz lookup exato no inventário completo. Não muda caixa,
  remove espaços, traduz símbolos nem inventa endpoint individual. Ausência
  produz `TransportError`.
- `get_timeframes(symbol, mode="OPTION")` retorna os timeframes configurados
  somente quando o mercado está OPEN e o modo ACTIVE; caso contrário retorna `()`.

`BTCUSDT` e `BTCUSDX`, por exemplo, continuam identidades diferentes. Um ativo
OPEN cujo OPTION está INACTIVE permanece consultável no inventário completo,
sem aparecer na seleção elegível. Os timeframes são lidos da configuração atual,
sem inferir que um timeframe observado autoriza execução.

A tradução preserva payouts como `Decimal`, configurações em `AssetMode` imutável
e o mapeamento `Asset.modes` somente para leitura. `model_dump()` continua
serializando as modalidades como um dicionário. Campos públicos incluem status,
timeframes, payout, order_type, doji_result e display_order quando disponíveis.
A ausência de symbolLabel usa o próprio símbolo como apresentação. Campos
adicionais do documento recebido não são copiados para `raw`.

## Cache e atualização

`asset_cache_ttl` define a validade por relógio monotônico. O cache é vinculado à
generation do contexto, conta e instância da sessão. Consultas concorrentes sem
cache compartilham uma atualização; respostas que chegam após mudança de contexto
são rejeitadas. Sessão expirada ou conta ausente/REAL falham antes de usar cache
ou iniciar uma chamada HTTP.

A primeira consulta bem-sucedida inicia uma tarefa interna de refresh a cada
`max(asset_cache_ttl / 2, 0.1)` segundos. Leituras de um cache ainda válido não
esperam o I/O de uma atualização em segundo plano. Um cache vencido espera a
atualização; falha de transporte, configuração malformada ou estado desconhecido
impede usar os dados antigos. O próximo acesso pode tentar atualizar novamente.
Não há retry de ordens nesse mecanismo; ele só atualiza a consulta de inventário.

O proprietário encerra a tarefa por `await market._stop_refresh()` antes de
fechar o contexto. Esse helper interno cancela e aguarda a tarefa, limpa o cache
e impede que uma consulta concorrente volte a iniciar o refresh durante o
encerramento. A integração desse cleanup pertence ao ciclo de vida do cliente.
Não há tarefas criadas pelo construtor.

## Validação e limites

Documento inválido, símbolo duplicado, modalidade desconhecida, status de mercado
ou modalidade desconhecido, timeframe malformado e payout inválido produzem
`TransportError` com mensagem sanitizada. O documento bruto e a exceção de
validação não são anexados ao erro. Modos conhecidos são OPTION,
RETRACTION_DURATION e RETRACTION_ENDTIME; estados conhecidos são OPEN/CLOSED e
ACTIVE/INACTIVE. Novos símbolos podem aparecer sem alteração no código.

Os testes de `test_market_inventory.py` usam respostas HTTP sintéticas, declaradas
como tal. A fixture documental `assets-continuous-session.json` registra a
proveniência das observações, mas não é apresentada como resposta bruta de parser.
Candles, streams e envio de ordens continuam dependendo de implementações e
validações próprias. Consultar um ativo elegível não comprova prontidão de ordens.
