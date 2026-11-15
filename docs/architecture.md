# Arquitetura

[Índice](README.md) · [API](api-reference.md) · [Configuração](configuration.md)

O `ebinex-sdk` é uma biblioteca Python assíncrona com HTTP e SockJS/STOMP nativos.
O núcleo não depende de navegador, interface gráfica ou servidor HTTP.

## Responsabilidades

| Camada | Responsabilidade |
| --- | --- |
| `client.py` | Fachada, conexão, encerramento e propriedade dos serviços |
| `config.py`, `models/`, `exceptions.py` | Configuração explícita, modelos imutáveis e erros tipados |
| `services/` | Autenticação, contas, mercado, histórico e execução de ordens |
| `transports/` | I/O HTTP e WebSocket, timeouts e fechamento |
| `protocols/` | Enquadramento incremental SockJS/STOMP, sem regras de negócio |
| `storage/` | AES-GCM, permissões, lock exclusivo e persistência durável |
| `_context.py` | Sessão, conta, geração, dependências e recursos compartilhados |
| `_realtime.py` | Leitor único, inscrições, heartbeat, relógio e recuperação |
| `_broker_clock.py` | Amostras do servidor, incerteza e deadline monotônico |
| `tools/` | Validação offline e diagnósticos manuais, fora do wheel |

## Ciclo de vida

Construir o cliente não faz I/O. `connect()` restaura ou autentica, confirma
identidade e TEST no servidor, carrega inventário e sincroniza realtime.
Os serviços compartilham contexto e transportes; não refazem login por consulta.
`websocket_factory` fornece um transporte novo por reconexão e é mutuamente
exclusivo com uma instância `websocket` injetada.

O supervisor mantém um leitor por conexão, receipts das inscrições, heartbeat
negociado e probes de prontidão. Reconexões usam backoff limitado e jitter;
eventos de gerações anteriores são isolados. `is_connected` indica STOMP;
`readiness` discrimina requisitos. Uma sessão de leitura READY pode manter
`orders_ready=False` por ausência de opt-in ou journal.

O inventário tem cache por sessão/conta/geração. Streams de candles compartilham
inscrições de rede, mas cada consumidor tem fila própria. Lacuna, overflow ou
desconexão encerra o iterador; não há replay ou preenchimento automático.

`disconnect()` cancela tarefas, fecha transportes e libera stores próprios,
preservando arquivos protegidos. Startup parcial e cancelamento também fazem
limpeza. Clientes fechados exigem uma nova instância.

## Execução e persistência

A execução é restrita a TEST/OPTION/M1. O coordenador fixa uma única próxima vela,
confere prontidão, conta, geração, elegibilidade, saldo, preço e deadline.
Serializa preparo/publicação até o aceite autoritativo; liquidações continuam
concorrentes. Deadlines são preservados na fila, sem deslocar sinais para outra vela.

Intenção e identidade são persistidas; DISPATCHING durável e relido precede os
bytes. A mesma identidade não produz segundo envio. Ambiguidade ou falha de agenda
bloqueia participantes já enfileirados; falha de journal bloqueia esse cliente.
Recuperação reconcilia por IDs exatos e não repete publicação. RECEIPT STOMP não
comprova aceite. Veja [execução](order-execution.md).

Sessão e journal usam namespaces separados, chave externa e posse exclusiva.
Restauração de autenticação exige validação no servidor. Chave incorreta,
adulteração ou permissões inseguras falham sem fallback. Detalhes operacionais
estão em [armazenamento protegido](protected-storage.md).

Dinheiro usa `Decimal`; datas públicas têm fuso. Estratégias, indicadores e
escolha de sinais pertencem ao consumidor. O [catálogo](protocol/README.md) e
as fixtures são dados de referência; não introduzem dependência de navegador no runtime.
