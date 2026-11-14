# Arquitetura do SDK Ebinex

## Objetivo desta entrega

Biblioteca Python independente, consumível por scripts e serviços, com runtime
nativo de consultas TEST, autenticação e conexão SockJS/STOMP supervisionada.
O runtime implementa execução TEST/OPTION/M1 com opt-in explícito e journal
protegido, a partir do contrato nativo observado sem `interactionProof`.
A integração e a homologação nativa da API pública de ordens ainda estão em
validação; funcionalidades sem contrato verificado falham explicitamente.

## Organização

```text
src/ebinex_sdk/
  client.py          Fachada pública e ciclo de vida
  config.py          Configuração e credenciais
  exceptions.py      Erros públicos
  _context.py        Dependências compartilhadas, geração, estado e recursos
  _realtime.py       Supervisor, leitor único, heartbeat e recuperação
  _broker_clock.py   Estimativa de relógio e orçamento temporal
  models/            Contas, ativos, candles, sessões e ordens
  services/          Autenticação, contas, mercado, histórico e execução durável
  transports/        I/O HTTP e WebSocket com ciclo de vida explícito
  protocols/         Enquadramento incremental SockJS e STOMP
  storage/           Persistência autenticada, permissões e posse exclusiva
tests/
  unit/              Validações e contratos offline
  integration/       Integrações reais somente com opt-in e marcador integration
  fixtures/          Evidências documentais e fixtures sintéticas separadas
examples/            Inspeção offline e consultas TEST com opt-in explícito
docs/protocol/       Catálogo, schema, cobertura e procedimento de coleta
tools/               Validação offline e diagnósticos manuais, fora do runtime
```

O cliente reúne `auth`, `accounts`, `market` e `orders`. Os serviços recebem a
mesma configuração e compartilham um contexto de cliente. Os transportes cuidam de
I/O; SockJS/STOMP cuidam do enquadramento das mensagens; os serviços traduzem o
contrato da corretora para modelos do SDK.

O contexto possui sessão, principal, conta selecionada, geração, transportes,
supervisor e stores que abriu. Nenhum construtor lê arquivos ou abre conexões.
Dependências podem ser injetadas explicitamente; `websocket_factory` cria um
transporte novo a cada reconexão e é mutuamente exclusivo com `websocket`.
`connect()` autentica ou restaura com validação no servidor, carrega inventário e
inicia a sincronização realtime. Um leitor por conexão despacha mensagens e
confirmações para filas limitadas; listeners locais não precisam consumir a fila
de eventos de outros serviços. Eventos antigos são isolados por geração.

O supervisor negocia heartbeat, detecta silêncio e tenta recuperação com backoff
limitado e jitter. `is_connected` reflete STOMP, enquanto o snapshot `readiness`
discrimina autenticação, TEST, heartbeat, relógio, inscrições, handshake,
reconciliação, journal e autorização nativa. `enable_test_orders=False` é o padrão;
autorizar ordens exige opt-in, sessão válida e conta TEST confirmada.
`proof_available` permanece disponível por compatibilidade, sem inventar prova.
Conectar o socket não libera publicação de ordens.
O relógio usa amostras de servidor, tempo monotônico e incerteza; amostras vencidas
não sustentam prontidão temporal.

O inventário tem cache por sessão/conta/geração e refresh em segundo plano;
consultas aquecidas não fazem login nem recarregam todo o inventário por chamada.
Candles OPTION M1/M5/M15 preservam lacunas explícitas e o histórico usa filtros/paginação
limitados. Estratégias, escolha de sinais e preenchimento de dados ausentes não
pertencem a essas camadas.

O stream OPTION M1/M5/M15 compartilha inscrições de mercado com receipts e filas independentes
por consumidor, sem ocupar a fila de ordens. Atualizações distintas da vela atual
são emitidas; duplicatas exatas são suprimidas. Lacunas, regressão de timestamp,
overflow e desconexão encerram o iterador explicitamente. Não há replay ou
preenchimento automático; o consumidor decide como reiniciar.

`market.operation_surface()` projeta contas por aliases e configurações dinâmicas
com geração e TTL, distinguindo descoberta, suporte de consulta/stream e suporte
de execução. M5/M15 foram verificados nativamente para leitura em CRXUSDT e exigem
configuração ativa por ativo. REAL continua somente inspecionável. A troca TEST
revalida o journal de destino antes de alterar conta/geração e recusa journals
anteriores com tentativas ainda não resolvidas. A execução permanece M1.

`orders.place(request, timing=...)` delega a um coordenador de execução no serviço.
Ele fixa uma única vela, limita a espera por prontidão e revalida prazo, sessão,
conta, geração, elegibilidade, saldo e preço antes da publicação supervisionada.
O coordenador serializa o preparo e a publicação até o aceite autoritativo,
preservando chamadas assíncronas e acompanhamento concorrente de liquidações.
A fila conserva deadlines; ambiguidade invalida entradas já enfileiradas e falha
de journal bloqueia esse cliente. Esses controles também são revalidados sob o
lock do transporte antes dos bytes.
O journal protegido registra identidade e intenção canônica, depois DISPATCHING
com confirmação de persistência antes de bytes. A mesma identidade não produz
segundo envio; ambiguidade é preservada e reconciliada por IDs, sem retry
automático. Confirmação STOMP não equivale a aceite. Agenda aceita divergente ou
não verificável preserva a ordem e gera erro tipado. Detalhes do contrato estão
em [order-wire.md](order-wire.md) e [session-contracts.md](session-contracts.md).

`disconnect()` interrompe refresh e supervisor, fecha transportes e libera stores,
preservando arquivos protegidos. Cancelamento e startup parcial também fazem
limpeza. Clientes fechados exigem nova instância. Invalidação local é uma ação
separada e remove autenticação sem apagar tentativas do journal.

## Escolhas iniciais

- Python 3.11+, `asyncio`, HTTPX, websockets e Pydantic 2.
- Layout `src`, distribuição `ebinex-sdk`, importação `ebinex_sdk`.
- Conta `TEST` confirmada no servidor; seleção validada por serviço.
- Valores monetários com `Decimal` e datas públicas com informação de fuso.
- Sem dependência de navegador, interface gráfica ou servidor HTTP no núcleo.
- Credenciais e tokens usam campos secretos e ficam fora dos arquivos versionáveis.
- Funcionalidades pendentes levantam `FeatureNotImplementedError`; não há respostas simuladas.
- Estratégias e indicadores pertencem aos consumidores do SDK.
- Persistência de autenticação opcional, com AES-GCM, chave externa e lock exclusivo.
- Journal protegido separado; sua presença não substitui autorização nem reconciliação.
- Execução restrita a TEST/OPTION/M1; REAL não é suportado.

## Evidência levantada

As consultas e o handshake possuem relatórios nativos sanitizados:
[autenticação/contas/inventário](protocol/native-read-only-report.json),
[histórico/candles](protocol/native-history-market-report.json) e
[SockJS/STOMP](protocol/native-realtime-report.json). Eles validam os contratos
individuais descritos nas amostras. O [probe da fachada](protocol/native-sdk-session-report.json)
validou conexão, recuperação e restart protegido curtos. A
[observação de uma hora](protocol/native-sdk-session-60min-report.json) concluiu
3600,030 segundos e 719 amostras READY, sem indisponibilidade amostrada, lacuna
de amostragem ou mudança de geração. Essa observação foi de consultas, com zero
ordens e `orders_ready=False`; não valida execução nem continuidade de um stream
de candles por uma hora. O restart desse relatório criou outra instância no
mesmo processo, sem credenciais. Renovação natural de token não foi observada.
As amostras não comprovam todos os cenários de reconexão ou homologação pública
de ordens. O cliente público usa HTTP e SockJS/STOMP; browser
continua sendo ferramenta de investigação, sem dependência no runtime.

- API HTTP observada: `https://api.ebinex.com`.
- Base SockJS observada: `https://ws.ebinex.com/ws`.
- Ativos: `/orders/availableSymbols`.
- Tempos de operação: configuração `configModes` de cada ativo/modalidade.

O [catálogo verificável](protocol/README.md) preserva essas observações por fonte,
horário, precisão, tipo de evidência, ambiente e modalidade. Há também projeções
de três ordens TEST/OPTION/M1 enviadas pelo navegador, estados PENDING/OPEN/WIN/LOSE
e uma reconexão limpa após liquidação no navegador. Separadamente, uma
[ordem diagnóstica nativa](protocol/native-sdk-demo-order-report.json) TEST foi
aceita e liquidada sem `interactionProof`, com UUID exato, alvo e histórico
confirmados. Esse teste usou transporte de baixo nível
(`public_orders_place_used=False`), não `orders.place()`. Sustenta o contrato
experimental TEST adotado pelo runtime, sem estabelecer suporte oficial,
universal ou REAL. O histórico permite classificação explícita de reconciliação,
mas uma busca sem resultado não autoriza repetir uma tentativa ambígua. Os detalhes
e lacunas por operação estão na [cobertura](protocol/coverage.md).

Essas observações não constituem documentação oficial da API e precisam ser
revalidadas antes da implementação de cada integração. O runtime não extrai
provas do navegador nem fabrica interações. O [relatório Linux](linux-validation.md)
documenta validação real de armazenamento e restauração sintética em WSL2,
mais a suíte offline do snapshot integrado: 791 testes passaram. Isso não
representa sessão ou execução nativa na corretora a partir de Linux.

## Separação entre investigação e runtime

`docs/protocol/catalog.json` é o manifesto estruturado. Seus modelos e o verificador
ficam em `tools/`, com schema JSON gerado dos mesmos modelos; não importam um
navegador para `src/ebinex_sdk/` nem implementam I/O do SDK. A validação estrutural,
a validação por Python e a prontidão são dimensões distintas. Um catálogo parcial
pode ser estruturalmente válido e continuar bloqueado para publicação de ordens.

As [fixtures documentais](../tests/fixtures/protocol/README.md) mantêm proveniência
e aliases sem dados privados. Elas não são capturas brutas suficientes para testar
um parser SockJS/STOMP. As [fixtures de parser](../tests/fixtures/parsers/README.md)
declaram sua natureza sintética; não provam tráfego observado. O
[workflow de coleta](protocol/capture-workflow.md) limita instrumentação temporária
e ações demo autorizadas; testes padrão permanecem offline e não criam ordens.

O estado visual de iframe/gráfico não participa da prontidão Python. Heartbeat
depende dos valores negociados no CONNECTED, e não apenas de constantes do bundle.
Os relatórios mantêm a distinção entre transporte, handshake de consulta,
autorização, aceite de ordem e resultado terminal.

A [persistência protegida](protected-storage.md) cifra identidade, conta TEST,
validade e dados permitidos, mantendo autenticação e journal em namespaces
distintos. A restauração precisa ser validada no servidor. Chave incorreta,
adulteração, permissões inseguras ou journal conhecido ausente falham sem fallback
em texto puro nem criação automática de outro namespace. Dados e chave precisam
de backups separados; não existe proteção externa antirrollback.

Referência pública consultada:
[cliente da Ebinex](https://app.ebinex.com/assets/index-CSzZS2o4.js).
