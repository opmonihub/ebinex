# Codecs offline de SockJS e STOMP 1.2

`protocols/` implementa apenas enquadramento. Não faz I/O, autenticação,
negociação de conexão, inscrição, liveness ou interpretação de ordens.
O sucesso destes testes não comprova integração Python com a Ebinex.

## SockJS

`encode_messages(Sequence[str]) -> str` produz o array JSON enviado pelo cliente,
sem prefixo `a`. `decode_packet(str) -> SockJSPacket` exige um único envelope
completo do servidor. Os tipos são `open` (`o`), `heartbeat` (`h`), `messages`
(`a[...]`) e `close` (`c[código,motivo]`). O fechamento expõe `close_code` e
`close_reason`, sem interpretar o motivo como erro de domínio.

`SockJSDecoder.feed(str | bytes)` retorna uma tupla de pacotes completos e retém
o sufixo incompleto. Aceita envelopes concatenados e divisões arbitrárias em
bytes UTF-8. O consumidor entrega cada `messages` ao decoder STOMP da mesma
conexão, em ordem; as duas camadas não se misturam.

## STOMP

`encode_frame(StompFrame) -> str` preserva o corpo textual e calcula
`content-length` em bytes UTF-8 quando há corpo. Um tamanho explícito divergente
é rejeitado. O corpo pode conter NUL quando delimitado por tamanho. Os headers
escapam barra invertida, CR, LF e dois-pontos; CONNECT e CONNECTED usam os headers
literais previstos pelo protocolo. Injeção de linhas nesses dois comandos é
rejeitada. Os headers de `StompFrame` são uma cópia imutável.

`StompDecoder.feed(str | bytes)` retorna `StompFrame | StompHeartbeat`, incluindo
ERROR e RECEIPT como frames normais. Aceita LF/CRLF, fragmentação em qualquer byte,
múltiplos frames e tamanho em bytes. O primeiro header repetido prevalece, sem
remover espaços. Escape desconhecido, UTF-8 inválido, comando desconhecido,
header inválido e terminador incompatível com tamanho geram erro.

`decode_frames(str)` é o atalho para um stream completo e retorna somente frames;
heartbeat é filtrado. O decoder incremental preserva os heartbeats para que um
futuro supervisor implemente negociação e liveness. RECEIPT não significa ordem
aceita e ERROR não é traduzido em um resultado de ordem pelo codec.

## Limites e falhas

Ambos recebem `max_frame_bytes` e `max_buffer_bytes` positivos, por padrão
1 MiB. STOMP também recebe `max_headers` (100). O limite de buffer inclui o
fragmento recebido na chamada a `feed`, antes da decodificação: chamadas grandes
devem ser divididas mesmo se contiverem muitos frames pequenos. O limite de
frame inclui comando, headers, separadores, corpo e terminador. Tamanho anunciado
acima do limite é rejeitado antes de aguardar o corpo.

`finalize()` verifica a ausência de fragmento pendente; use ao terminar o stream.
Truncamento e outras falhas levantam
`protocols._errors.ProtocolDecodeError`, subclasse de `TransportError`, sem
reproduzir dados recebidos na mensagem da exceção. Após qualquer falha, descarte
o decoder e crie outro para a próxima conexão. Estes codecs são textuais UTF-8;
corpos binários STOMP arbitrários não fazem parte do contrato atual `body: str`.

Os testes e [fixtures sintéticas](../../tests/fixtures/parsers/README.md) são
offline e explicitamente distintos das evidências documentais do catálogo.
