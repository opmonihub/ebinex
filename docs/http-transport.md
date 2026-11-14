# Transporte HTTP

`HttpxTransport` implementa `HttpTransport` com um cliente HTTPX assíncrono
compartilhado, criado somente na primeira requisição. O construtor não abre
conexões nem lê configuração do ambiente. Um transporte pertence a um único
loop `asyncio`; seu proprietário deve chamar `await close()` ao encerrar.

```python
from ebinex_sdk.config import ClientConfig
from ebinex_sdk.transports.http import HttpxTransport

transport = HttpxTransport(ClientConfig())
try:
    # Exemplo de uso; executar esta chamada faz I/O real.
    data = await transport.request("GET", "/orders/availableSymbols")
finally:
    await transport.close()
```

O transporte não autentica, escolhe conta nem valida contratos da corretora.
A implementação de I/O e os testes offline não demonstram login nativo ou
homologação de consultas na Ebinex. Serviços continuam responsáveis pela
tradução dos documentos recebidos para modelos públicos.

## Requisições e respostas

`request(method, path, *, params=None, payload=None, headers=None)` preserva o
contrato anterior e acrescenta headers explícitos por chamada. `params` aceita
um mapeamento de strings; `payload` é um objeto JSON serializável. Headers,
Authorization e cookies explícitos não se tornam defaults de outras chamadas.
Cookies recebidos pelo cliente não são usados para construir novas requisições;
a camada de autenticação deve fornecer o material necessário explicitamente.

URLs absolutas precisam ter a mesma origem de `http_base_url`. URLs com
credenciais, fragmentos, caminhos que começam com `//`, barras invertidas e
caracteres de controle são rejeitadas antes do envio. Redirecionamentos não são
seguidos. A configuração HTTPX usa `trust_env=False`, sem proxies, credenciais
ou autoridades certificadoras carregadas implicitamente do ambiente.

`request_timeout` limita leitura, escrita e espera pelo pool;
`connection_timeout` limita a conexão. Não existe retry automático para nenhum
verbo, inclusive POST. Falha ou timeout após envio podem ter resultado ambíguo;
o transporte não autoriza repetir uma ordem.

Respostas JSON são decodificadas com `Decimal` para números fracionários,
preservando precisão, e `int` para inteiros. NaN e Infinity são rejeitados.
Respostas 204 e 205 retornam `None`; demais sucessos precisam conter JSON válido.

## Erros e diagnóstico

- HTTP 401/403: `AuthenticationError`.
- HTTP 429: `RateLimitError`, subtipo de `TransportError`.
- JSON inválido: `InvalidResponseError`, subtipo de `TransportError`.
- Outros status fora de 2xx, rede, timeout, destino inválido e falha de cleanup:
  `TransportError`.

Os dois subtipos específicos são importados de `ebinex_sdk.transports.http`.
Erros contêm mensagens fixas ou somente o status HTTP. Não carregam request,
response, URL, headers, corpo ou a exceção original em `__cause__`/`__context__`.
Como em qualquer código Python, depuradores que capturam variáveis locais e
ferramentas externas que imprimem o código do consumidor precisam de sua própria
política de proteção; não escreva segredos literais no código.

Durante operações deste transporte, filtros nos loggers padrão `httpx` e
`httpcore` substituem mensagens e argumentos por diagnóstico sanitizado,
inclusive em DEBUG, antes dos handlers. Também removem informações de exceção
desses registros. O contexto é local à tarefa; chamadas independentes de outros
clientes mantêm seus diagnósticos. Não há logs de payloads no SDK. Instrumentação
externa, handlers que capturam dados fora do logging padrão e implementações
personalizadas do transporte HTTPX devem respeitar o mesmo contrato de segredo.

## Ciclo de vida e testes

`close()` é idempotente, rejeita novas requisições e compartilha uma única tarefa
de cleanup. Cancelar quem aguarda o fechamento não cancela essa tarefa; uma nova
chamada pode aguardar sua conclusão. Cancelar uma requisição propaga
`asyncio.CancelledError`, permitindo que HTTPX libere a resposta. O proprietário
ainda deve encerrar o transporte em `finally`.

`HttpxTransport(config, transport=httpx.MockTransport(handler))` permite
injetar respostas sintéticas, sem rede. A instância assume a propriedade desse
transporte, fechando-o mesmo quando nenhuma requisição foi iniciada. Os testes
em `tests/unit/test_http_transport.py` são offline e não enviam ordens reais.
