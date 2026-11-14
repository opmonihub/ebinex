# Diagnóstico estático do ebinexpy

Investigação pública em 2026-11-14. Repositório solicitado:
[felipygs/ebinexpy](https://github.com/felipygs/ebinexpy).
HEAD analisado: [`37359bdb7085ca66bd996b6f2c88ce4238a01676`](https://github.com/felipygs/ebinexpy/commit/37359bdb7085ca66bd996b6f2c88ce4238a01676),
Release 0.1.2, data de autor/committer `2026-07-11T18:32:02Z`.
A API do GitHub retornou árvore completa e seis commits, todos de 2026-07-11.
Há 126 dias de calendário entre essas datas; idade isolada não prova incompatibilidade.

Foram lidos fontes públicas pinadas por SHA e metadados GitHub. Nenhum módulo,
teste, exemplo, comando Node ou dependência do projeto foi executado/instalado.
Não houve clone, login, ordem ou acesso a `.env`, estado privado, logs de execução
ou conteúdo de fixtures externas. Literais semelhantes a credenciais foram
suprimidos antes de exibir trechos. Código de persistência foi apenas inspecionado;
nenhum arquivo de sessão foi aberto.

## Achados prioritários

1. **O código deles não resolve a aquisição de `interactionProof`.** O builder
   [orders/wire.py:84–100](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/orders/wire.py#L84-L100)
   retorna somente `binaryOrderType`, `accountId`, `candleTimeFrame`,
   `candleEndTime`, `symbol`, `direction`, `invest`, `asset` e `price`.
   Não inclui prova nem identidade estável de tentativa. Nos 40 arquivos Python
   de runtime, a busca literal sem distinção de maiúsculas teve zero ocorrências
   de `interactionProof`, `clientOrderID`, `isTrusted`, `getSnapshot`, Playwright,
   Selenium, Puppeteer, `order-ready` e `resume-ready`. A leitura do builder e
   transportes não identificou aquisição alternativa, extração de prova do
   navegador ou fabricação de telemetria. É ausência no código inspecionado,
   não prova de que o servidor dispensa autorização.
2. **Publicação usa STOMP sem prova, não um endpoint REST alternativo validado.**
   [orders/service.py:63–93](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/orders/service.py#L63-L93)
   envia `/user/topic/execute`, serializa o intervalo até confirmação com lock
   e mantém uma única future. O
   [supervisor:225–234](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/supervisor.py#L225-L234)
   apenas serializa o corpo em SEND JSON; não acrescenta autorização por ordem.
   O raw permite requests arbitrários, mas isso não documenta uma rota REST
   homologada de execução nem um canal oficial de credenciamento.
3. **O alvo temporal difere da fonte ativa catalogada.** O serviço externo
   [calcula](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/orders/service.py#L46-L50)
   `candleEndTime = (floor(now/T) + 1) * T`, com fallback para relógio local.
   Nosso [catálogo](catalog.json), regra de alvo OPTION, registra a fonte ativa
   como `(floor(serverTime/T) + 2) * T`. Com o mesmo instante, em M1 a diferença
   é 60.000 ms. Essa diferença de contrato deve ser resolvida documentalmente
   antes de qualquer execução; nenhum payload foi publicado para testá-la.
4. **Há intenção e código de teste live, sem comprovação atual nesta revisão.**
   O [teste live:122–169](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/tests/integration/demo/test_live_demo.py#L122-L169)
   prevê uma ordem TEST e liquidação sob opt-in separado. A
   [tarefa 12.7](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/openspec/changes/define-ebinexpy-core-library/tasks.md#L105-L111)
   está marcada como executada. Essas afirmações não incluem, nas páginas
   revisadas, uma execução nativa atual com relatório datado verificável.
   Já o [DummySupervisor:109–119](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/tests/unit/orders/test_orders.py#L109-L119)
   fabrica confirmação a partir de fixture. Sua existência explica o teste
   offline, sem demonstrar aceitação pelo servidor de novembro.

**Conclusão limitada:** o projeto oferece um caminho de execução sem prova que
pode refletir contrato anterior. Não foi demonstrado nesta revisão que esse
caminho funcione ou seja rejeitado hoje. A existência de código, release ou
checkbox não libera nosso envio. Não há mecanismo suportado novo de aquisição
de autorização para implementar a tarefa 8.2. A fonte frontend atual observada
inclui prova, mas não demonstramos rejeição do servidor quando ela falta. É o
marco explícito do nosso design que impede implementar sua omissão sem rever
o requisito; não uma rejeição de servidor já comprovada.

## Mapa de login, sessão e rede

| Área | Método encontrado | Implicação para nosso SDK |
| --- | --- | --- |
| Configuração | [config.py:14–27](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/config.py#L14-L27): mesmos origins API e SockJS, TEST padrão. | Corroboração de localização; não é documentação oficial da plataforma. |
| Login | [auth/service.py:24–45](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/auth/service.py#L24-L45): restaura cache local ou POST `/auth/login` com credenciais e opções de sessão/CAPTCHA fixadas no código. | Não é negociação de desafio nem autorização de ordens. Não copiar sentinela para contornar CAPTCHA/2FA. |
| Resposta de login | [auth/wire.py:17–55](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/auth/wire.py#L17-L55): extrai material da própria resposta HTTP e decodifica expiração JWT. | Não extrai browser. Decodificar `exp` não valida assinatura nem vínculo de execução. |
| Persistência | [auth/store.py:52–103](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/auth/store.py#L52-L103): JSON com token, permissões POSIX e troca atômica; sem criptografia nesse caminho. | Não substituir nosso armazenamento protegido por esse formato. |
| REST | [http.py:24–53](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/http.py#L24-L53): HTTPX/TLS, headers de tenant/Bearer/conta, erro 401. [client.py:98–110](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/client.py#L98-L110) permite reautenticação. | Compatível com a abordagem nativa; esta revisão não fez login nem renovação. |
| Conta | [accounts/service.py:23–44](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/accounts/service.py#L23-L44): lista contas, escolhe ambiente e consulta perfil. | Rotas já têm evidência própria no SDK atual. |
| SockJS/STOMP | [sockjs.py:27–35](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/sockjs.py#L27-L35), [websocket.py:24–42](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/websocket.py#L24-L42): URL com identificadores aleatórios e autorização da própria sessão, open SockJS, CONNECT/CONNECTED. | Nenhum requisito de navegador aparece nesse caminho. Não copiar URLs autenticadas. |
| Prontidão | [client.py:141–172](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/client.py#L141-L172) inscreve conta/execute; [supervisor:148–160](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/supervisor.py#L148-L160) marca pronto após enviar SUBSCRIBE. | Não equivale aos nossos receipts, handshakes, relógio, journal e prova exigidos para ordens. |
| Dados/histórico | [market/service.py:31–103](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/market/service.py#L31-L103) usa inventário e aggregatedTrades; [orders/service.py:95–156](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/orders/service.py#L95-L156) consulta histórico filtrado e busca por ID localmente. | Podem sugerir casos de teste; filtros, paginação e lacunas exigem evidência atual própria. |

Há diferenças de supervisão relevantes: o
[heartbeat:163–173](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/transport/supervisor.py#L163-L173)
usa intervalo configurado e timeout de recepção de três intervalos. O transporte
aceita CONNECTED sem usar seus valores para negociar essas tarefas. SUBSCRIBE
não solicita receipt, e o
[dispatcher:209–211](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/src/ebinexpy/client.py#L209-L211)
ignora frames diferentes de MESSAGE. Não transportar essa prontidão mais fraca
para nosso canal de execução. O estado de tentativa também permanece em memória
no serviço inspecionado, sem journal durável por identidade de sinal.

## Qual era o método de diagnóstico?

Não há arquivo dedicado com nome de diagnóstico/probe/capture na árvore HEAD.
O [changelog:3–6](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/CHANGELOG.md#L3-L6)
declara remoção de ferramentas Node/Playwright de pesquisa. No commit anterior
`bcf85145a6ee62403f15a61d470b3792f5690d9b`,
[package.json](https://github.com/felipygs/ebinexpy/blob/bcf85145a6ee62403f15a61d470b3792f5690d9b/package.json)
declara `explore:traderoom` e `capture:screens`, apontando para scripts `.mjs`
de pesquisa, com Playwright como dependência de desenvolvimento. Esses dois
scripts não constam na árvore pública daquele commit; seu funcionamento não
pode ser reconstruído apenas pelos nomes. Nada foi executado.

O [design:3–7](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/openspec/changes/define-ebinexpy-core-library/design.md#L3-L7)
declara pesquisa demo sanitizada como base de contratos. A parte reproduzível
por leitura é o roteiro do
[teste somente consulta:23–98](https://github.com/felipygs/ebinexpy/blob/37359bdb7085ca66bd996b6f2c88ce4238a01676/tests/integration/demo/test_live_demo.py#L23-L98):
autenticar, confirmar TEST, consultar conta/inventário/histórico, observar dados
de mercado e testar lifecycle. Existe também um teste que força token inválido
para provocar reautenticação; não foi reproduzido durante nossa observação contínua.

Aplicamos a metodologia comparativa **às evidências já coletadas**, sem executar
os testes externos ou iniciar nova sessão: nosso
[relatório de implementação](../implementation-report.md) já referencia login,
TEST, inventário, histórico, restart protegido e STOMP nativos;
[native-m1-stream-report.json](native-m1-stream-report.json) registra somente
consulta do gráfico. Nenhum desses êxitos demonstra aquisição de prova ou
execução nativa. A diferença de campos e alvo foi comparada estaticamente.

## O que reaproveitar e próximos testes seguros

- Usar o projeto como referência secundária de contratos para HTTPX,
  SockJS/STOMP, mapeamento CALL/PUT, filtros de histórico e casos de falha.
  Só incorporar comportamento que concorde com evidência atual e nossos contratos.
- Não copiar o envio sem prova, o fallback temporal local, a confirmação por
  future única sem `clientOrderID`, a persistência JSON sem cifra ou a prontidão
  por envio de inscrições como substitutos dos nossos marcos de execução.
- Comparar offline os campos do payload e fórmulas temporais com o catálogo;
  solicitar evidência pública datada do teste live e o contrato oficial de
  credenciamento/autorização para clientes nativos TEST. Não reutilizar provas.
- Depois da observação em curso, testar somente consultas já autorizadas quando
  houver lacuna concreta; não iniciar novo login, invalidar sessão ou executar
  o teste de ordem do repositório para diagnosticar este bloqueio.
- Para HTTP 403 anterior, não concluir dependência de Brave: esta frente obteve
  os fontes GitHub por HTTPX, e o SDK já possui consultas Ebinex HTTPX nativas.
  O coordenador também relatou respostas distintas entre urllib e HTTPX no mesmo
  Windows/origin. Isso limita o diagnóstico ao caminho HTTP/cliente; causa exata
  de headers, TLS ou filtro não foi isolada e não autoriza spoof/bypass.

Proveniência, hashes dos arquivos decisivos e limites estão na
[fixture documental](../../tests/fixtures/protocol/ebinexpy-diagnostic-review.json).
