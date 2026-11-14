# Fixtures sintéticas de enquadramento

Todos os arquivos deste diretório foram escritos manualmente para os contratos
offline dos codecs, a partir das regras de enquadramento SockJS e STOMP 1.2.
Não são capturas, projeções de tráfego nem evidência de integração com a Ebinex.
Não contêm identidade, conta, cookie, token ou ordem real.

- `synthetic_sockjs.txt`: abertura, heartbeat, mensagem e fechamento concatenados.
- `synthetic_stomp.txt`: heartbeat, CONNECTED, RECEIPT e ERROR concatenados;
  contém terminadores NUL reais. O heartbeat anunciado é um valor de teste.

As divisões em todos os offsets, UTF-8, escapes, limites e casos inválidos são
gerados nos testes unitários. As fixtures documentais de `../protocol/` continuam
separadas e não são tratadas como envelopes brutos de parser.
