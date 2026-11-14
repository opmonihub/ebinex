# Diagnóstico estático de bexa e ebinexpy

Coleta: 2026-11-14, 10:50 UTC. Escopo: código público, leitura sem execução,
sem autenticar na Ebinex e sem ordens. Resultado: **bexa não apresenta uma solução
de aquisição de `interactionProof`; delega o envio a ebinexpy, cujo payload
inspecionado omite esse campo.** A omissão não comprova aceitação pelo servidor
atual e não resolve o bloqueio de autorização deste SDK.

## Fontes e reprodutibilidade

| Fonte primária | Referência fixada |
| --- | --- |
| bexa | [Commit 743a748](https://github.com/felipygs/bexa/commit/743a748eb7700b47485bd0c47d4ef714bebd22eb), datado de 2026-07-13T12:26:49Z |
| Dependência declarada | [pyproject.toml, linhas 13–15](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/pyproject.toml#L13-L15): ebinexpy >=0.1.2,<0.2; essa faixa não fixa o ambiente instalado de um terceiro |
| ebinexpy | [Commit 37359bd](https://github.com/felipygs/ebinexpy/commit/37359bdb7085ca66bd996b6f2c88ce4238a01676), datado de 2026-07-11T18:32:02Z; `main` e tag `v0.1.2` apontavam para ele na coleta |
| Distribuição publicada | [Metadados PyPI 0.1.2](https://pypi.org/pypi/ebinexpy/0.1.2/json), wheel publicado em 2026-07-11T18:33:28.332575Z |

O wheel foi lido como ZIP em memória, sem instalar ou importar seu código.
SHA-256 conferido com o PyPI:
`50ee04f404e6ac749c5ae30c230704dfccea9901a4f4bbb71965c48aa4f07d0e`.
Os seis arquivos centrais de auth, client, orders/wire, orders/service,
transport/supervisor e transport/websocket são idênticos, byte a byte, entre o
wheel e esse commit. Isso evita atribuir à publicação um comportamento encontrado
somente em uma branch posterior.

As árvores e fontes foram consultadas por GitHub API/raw/codeload. A busca textual
cobriu 30 módulos de bexa e 39 de ebinexpy, excluindo arquivos com nomes referentes
a sessão/store/cookie/token. Não foram lidos `.env`, conteúdo de stores, cookies,
tokens ou logs privados; fixtures de login/sessão também foram excluídas. A
[projeção JSON](../../tests/fixtures/protocol/bexa-diagnostic-review.json) registra
SHAs, hashes, linhas e limitações. Nenhum script ou teste externo foi executado.

## O caminho implementado

1. **bexa cria outro SDK.** A
   [factory, linhas 13–41](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/src/bexa/connection/factory.py#L13-L41)
   monta `ebinexpy.ClientConfig` e `EbinexClient`. O
   [serviço de execução, linhas 38–81](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/src/bexa/execution/service.py#L38-L81)
   valida, obtém preço pelo feed e chama `place_order`; não implementa o protocolo.
2. **O login é HTTP nativo na dependência.** O
   [AuthService, linhas 24–45](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/auth/service.py#L24-L45)
   usa POST `/auth/login`, email/senha, `keepLoggedIn=True` e um marcador fixo em
   `captchaCode`. Esse método não contém fluxo de desafio 2FA/CAPTCHA. É descrição
   do código, não recomendação para copiar o marcador ou contornar desafio.
3. **O socket é SockJS/STOMP nativo.** O
   [transporte, linhas 24–44](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/websocket.py#L24-L44)
   espera abertura SockJS e CONNECTED. O
   [cliente, linhas 151–172](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/client.py#L151-L172)
   configura apenas as inscrições essenciais de usuário e execute.
4. **A prontidão é mais estreita.** O
   [supervisor, linhas 148–161](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/supervisor.py#L148-L161)
   marca ready após conectar e publicar SUBSCRIBE. A
   [inscrição dinâmica, linhas 208–223](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/supervisor.py#L208-L223)
   também não aguarda RECEIPT. Os módulos inspecionados não implementam os probes
   `order-ready`/`resume-ready` do cliente ativo atual.
5. **A ordem usa STOMP.** O
   [OrderService, linhas 39–89](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/orders/service.py#L39-L89)
   calcula preço/horário, serializa o intervalo de submissão e envia para
   `/user/topic/execute`. O
   [builder, linhas 84–100](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/orders/wire.py#L84-L100)
   contém os campos de conta, ativo, modalidade, direção, investimento, timeframe,
   preço e término. Não contém `interactionProof` nem identificador de ordem do
   cliente. Não há fallback REST de execução nesse caminho tipado.

Não foram identificadas aquisição nativa de prova, extração de prova de browser
ou fabricação de telemetria nesse fluxo. O achado é **omissão da prova**, não uma
técnica alternativa de produzi-la. Não se conclui que o servidor aceite ou rejeite
essa omissão: isso não foi testado e o código inspecionado antecede nossa coleta.

## Diferenças que explicam a aparente facilidade

| Tema | bexa / ebinexpy inspecionados | Situação deste SDK |
| --- | --- | --- |
| Autorização | Envio sem `interactionProof`; nenhum mecanismo de aquisição identificado | Fonte ativa e envios normais da UI incluem o campo; aquisição nativa suportada permanece sem solução |
| Prontidão | CONNECTED e publicação das inscrições bastam para ready | Consultas exigem receipts, nonce de resume-ready e relógio; ordens exigem também autorização, journal e reconciliação |
| Identidade | Lock e um Future por janela de envio; depois, tracking por broker ID | Design exige identidade estável de sinal e journal durável antes de bytes; envio ainda não implementado |
| Vela | `candleEndTime` recebe a próxima fronteira, `floor(now/T)*T+T` | Catálogo do cliente ativo registra término em `floor(now/T)*T+2*T` para entrada na próxima vela; divergência exige confirmação, não cópia |
| Prazo final | Guard do bexa ocorre antes de awaits de mercado/preço; dependência pode usar relógio local | Design exige nova checagem temporal antes de bytes e relógio fresco; implementação de preflight/envio continua pendente |
| Evidência | Código, fixtures e suíte live opt-in presentes | Relatórios de consultas nativas por etapa; zero ordens Python homologadas |

A divergência temporal é concreta no código:
[ebinexpy orders/service.py, linhas 46–50](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/orders/service.py#L46-L50)
calcula a próxima fronteira e o builder a chama de `candleEndTime`. Às 12:34:10,
em M1, isso produz 12:35:00; nossa referência atual de entrada na vela seguinte
tem término 12:36:00. A comparação usa o registro `order-scheduling` do
[catálogo local](catalog.json), não um envio experimental. Não determina como o
servidor trataria hoje esse payload.

O corte temporal inicial está em
[guards.py, linhas 53–62](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/src/bexa/execution/guards.py#L53-L62),
antes de consultas e snapshot no serviço de execução. Além disso,
[timing.py, linhas 190–220](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/src/bexa/execution/timing.py#L190-L220)
completa horários ausentes a partir da agenda local. Esse fallback não demonstra
que o broker aceitou a vela desejada. Nosso design pede preservar a ordem real e
classificar agenda ausente/divergente explicitamente.

## O que os testes e o método de investigação demonstram

O
[teste unitário de ordens, linhas 110–119](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/tests/unit/orders/test_orders.py#L110-L119)
tem supervisor falso que chama diretamente o handler de confirmação. Ele exercita
a lógica local e não comprova que o servidor recebeu ou autorizou o payload.

A
[suíte demo, linhas 23–27 e 122–169](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/tests/integration/demo/test_live_demo.py#L23-L27)
exige opt-in para rede e outro para uma ordem TEST. Sua existência não é resultado
de execução. O [CI, linhas 18–23](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/.github/workflows/ci.yml#L18-L23)
roda pytest/build sem habilitar esses gates. O
[checklist OpenSpec, linha 111](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/openspec/changes/define-ebinexpy-core-library/tasks.md#L111)
declara aceitação demo concluída, mas o conjunto inspecionado não fornece um
relatório datado/correlacionado que valide agora a ausência da prova.

O [design, linhas 3–7 e 158–165](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/openspec/changes/define-ebinexpy-core-library/design.md#L3-L7)
descreve pesquisa de protocolo, projeção em fixtures, testes offline e aceitação
demo. Não foi encontrado um programa especial de diagnóstico que produza uma
autorização suportada; o método reaproveitável é a separação de wire/parsers e
testes por camada. Nosso catálogo acrescenta fontes fixadas, data, natureza da
evidência e limite de cada alegação.

Há uma pista histórica concreta de ferramentas de investigação: o
[CHANGELOG 0.1.2, linhas 3–6](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/CHANGELOG.md#L3-L6)
registra a remoção de ferramentas Node/Playwright. Na versão anterior
`v0.1.1`, commit `bcf85145a6ee62403f15a61d470b3792f5690d9b`, o
[package.json, linhas 5–10](https://github.com/felipygs/ebinexpy/blob/bcf85145a6ee62403f15a61d470b3792f5690d9b/package.json#L5-L10)
declara estes comandos, **não executados nesta revisão**:

```text
node research/explore-traderoom.mjs
node research/capture-main-screens.mjs
```

O manifesto declara Playwright 1.61.1; os dois arquivos `research/*.mjs` não estão
na árvore versionada inspecionada dessa tag. Portanto há evidência de intenção de
explorar a sala/capturar telas no navegador, mas não código disponível desses
scripts para afirmar como autenticavam, coletavam frames ou diagnosticavam prova.
Isso também não significa que o runtime Python extraia material do browser.

O diagnóstico operacional que bexa disponibiliza é `bexa status`:
[cli.py, linhas 47–63](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/src/bexa/cli.py#L47-L63)
abre uma sessão e consulta perfil, saldo e inventário. Ele imprime campos de
perfil e saldo; não é relatório sanitizado de protocolo nem teste de autorização
de ordem. A entrada da CLI também carrega `.env` automaticamente
([linhas 31–44 e 229–230](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/src/bexa/cli.py#L31-L44)).
Não foi executado, tampouco foram lidos seus arquivos de configuração privada.

Quanto a erros, a dependência traduz 401 para erro genérico de autenticação e
outros status HTTP para método/caminho/status
([http.py, linhas 39–52](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/http.py#L39-L52)).
O STOMP ERROR durante connect também vira erro genérico. A
[redaction, linhas 23–49](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/core/logging.py#L23-L49)
trata padrões de texto e chaves sensíveis; a CLI usa `log.exception` no erro
inesperado ([linhas 251–254](https://github.com/felipygs/bexa/blob/743a748eb7700b47485bd0c47d4ef714bebd22eb/src/bexa/cli.py#L251-L254)).
Esses pontos ajudam a localizar a etapa da falha, mas não explicam por si só
diferenças de acesso ao bundle entre clientes HTTP, desafio de login ou recusa
de execução. Não foi inspecionado log de execução de terceiros.

Como contexto adicional, a
[issue pública 1](https://github.com/felipygs/ebinexpy/issues/1), aberta em
2026-11-03 e sem comentários na coleta, pergunta sobre 2FA e autenticação de bots.
É pergunta de usuário, não resposta oficial nem prova de suporte.

## Próximos passos úteis

1. Preservar o bloqueio de `orders.place` e usar a comparação para revisar o
   envelope atual: prova, identificador do cliente, geração, handshake e término
   da vela. Não testar hipóteses de omissão publicando ordens.
2. Pedir um contrato suportado de execução nativa à Ebinex, incluindo o tratamento
   de autorização e 2FA. O código público não responde essa parte.
3. Aproveitar a metodologia de pequenos testes de wire/lifecycle, com fakes
   explicitamente sintéticos. Manter relatórios nativos separados e correlacionados.
4. Continuar os probes read-only já autorizados deste SDK. Login, fontes públicas
   e feed funcionando não demonstram autorização de ordens nem removem os marcos
   ainda abertos do [relatório de implementação](../implementation-report.md).
5. Para o problema de diagnóstico de acesso, comparar a mesma URL pública com
   clientes distintos e registrar somente URL sem query privada, status, tipo de
   conteúdo, tamanho e hash; separar 403 do cliente HTTP, 404 de um caminho de
   documentação e erro STOMP. O repositório não oferece um atalho documentado que
   converta essas falhas em autorização. Reutilizar a sessão do probe já ativo
   quando houver uma consulta autenticada necessária, sem abrir novo login nesta
   observação de uma hora.

Não houve alteração de runtime, instalação externa, nova sessão autenticada,
extração de material do browser ou publicação de ordem nesta revisão.
