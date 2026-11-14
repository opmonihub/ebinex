# Transporte WebSocket SockJS

`transports.websocket.WebsocketsTransport(config, http, connector=None)` implementa
somente I/O textual. O construtor não abre recursos. `http` é o pool compartilhado,
pertence ao cliente e não é fechado pelo transporte WebSocket. O pool deve permitir
explicitamente a origem de `sockjs_base_url`, além da origem HTTP da API; uma origem
arbitrária não recebe autorização implícita.

## Caminho observado

Uma reconexão limpa no navegador em 2026-11-14 confirmou:

- `GET https://ws.ebinex.com/ws/info` com parâmetros `authorization` e `t`;
- resposta 200 com campos `entropy`, `origins`, `cookie_needed` e `websocket`,
  incluindo `cookie_needed=true` e `websocket=true`;
- socket `wss://ws.ebinex.com/ws/{server}/{session}/websocket`, `server` com três
  dígitos e `session` com oito caracteres, com somente `authorization` na query;
- abertura SockJS `o` antes da negociação STOMP; CONNECTED 1.2 e heartbeat 5000/5000
  nessa coleta, sem fixar os valores de heartbeat como requisito do servidor.

O transporte gera novos identificadores aleatórios de caminho, não reaproveita a
sessão privada do navegador e codifica o token na query. O timestamp `t` é local,
serve apenas para cache bust e não sincroniza o relógio do broker. O campo
`websocket` precisa ser literalmente `true`; resposta incompatível falha antes de
abrir socket. `cookie_needed` não comprova que um cookie particular ou um header
Origin seja obrigatório. O transporte não importa cookies nem presume Origin da
aplicação; essas exigências ainda dependem de validação nativa.

`http`/`https` configurados são convertidos em `ws`/`wss` na mesma origem e caminho.
Credenciais embutidas na URL base, query ou fragmento são rejeitados antes de enviar
token. O conector nativo usa `websockets.asyncio.client`, desabilita proxies de
ambiente e redirects, evitando redirecionar a query autenticada para outro destino.
Não há fallback SockJS para outro transporte nem retry automático.

## Mensagens e ciclo de vida

`connect(SecretStr)` consulta info e estabelece o socket dentro de
`connection_timeout`. Ele não consome `o` nem envia CONNECT STOMP. `receive()`
retorna exatamente o envelope textual recebido e `send(str)` envia exatamente o
texto fornecido; os codecs cuidam dos arrays SockJS e dos frames STOMP. Frames
binários ou strings com UTF-8 inválido falham com `TransportError`.

Há somente um leitor ativo e envios são serializados. `send` usa `request_timeout`;
falha, timeout ou cancelamento depois de iniciada a escrita fecha o socket e não
autoriza repetir a mensagem. `receive` pode aguardar enquanto a conexão estiver
ociosa: liveness/heartbeat e seu timeout pertencem ao supervisor. O ping WebSocket
automático está desabilitado para não substituir o heartbeat negociado STOMP.
O buffer de mensagens do conector usa `event_queue_size` e o tamanho máximo de
mensagem nativo permanece limitado pelo default da dependência.

`close()` é terminal e idempotente, cancela abertura/leitura/escrita pendentes e
fecha um socket que eventualmente conclua abertura durante essa corrida. Vários
waiters compartilham o fechamento; cancelar um waiter não abandona o cleanup.
Após close é necessária uma nova instância para outra conexão. Cancelamentos do
consumidor são preservados, erros de I/O recebem mensagens tipadas sem o conteúdo
original e sem encadeamento para a exceção privada.

Diagnósticos de `websockets` e do logger dedicado são redigidos no contexto da
operação, incluindo tarefas internas criadas durante abertura. URI autenticada,
headers, corpos e motivos de erro não devem aparecer em logs, inclusive DEBUG.
Diagnósticos de clientes independentes permanecem intactos.

Os testes são sintéticos e offline. Este transporte não implementa inscrições,
dispatcher, reconexão supervisionada, prova ou ordens. A conclusão da etapa 6.1
continua dependendo da conexão Python opt-in e do relatório nativo correspondente;
o sucesso dos testes não substitui essa evidência.
