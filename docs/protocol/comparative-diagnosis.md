# Diagnóstico comparativo: Brave, ebinexpy e bexa

Coleta em 2026-11-14. A comparação separa acesso público, sessão de consultas e
execução de ordens. Os dois projetos foram inspecionados estaticamente; nenhum
código externo foi instalado ou executado e nenhuma ordem foi enviada.

O resultado não aponta uma correção de login pendente no SDK: autenticação TEST,
consultas e SockJS/STOMP já possuem evidência nativa. O código externo não fornece
um mecanismo suportado de aquisição de `interactionProof`. Também não permite
concluir que o servidor atual aceite ou rejeite ordens sem esse campo.

## Acesso público: comparação controlada

O [relatório de acesso público](native-public-access-diagnostic.json) registra
GETs às mesmas URLs no mesmo computador, sem autenticação ou estado do browser:

| Cliente | Dois bundles públicos | Três caminhos de documentação verificados |
| --- | --- | --- |
| Brave, fetch sem credenciais | 200; hashes iguais aos registrados | 404, `NoResourceFoundException` |
| HTTPX, `trust_env=True` | 200 | 404, `NoResourceFoundException` |
| HTTPX, `trust_env=False` | 200 | 404, `NoResourceFoundException` |
| urllib padrão | 403 para o bundle principal | 403 para `/v3/api-docs` |

Os outros dois caminhos foram `/swagger-ui/index.html` e `/swagger-ui.html`;
eles não constam do ensaio urllib deste relatório. Os hashes dos bundles coincidem com a
coleta anterior, inclusive o código público relacionado à prova de interação.

O 403 observado depende do cliente/caminho de acesso. Cabeçalhos, TLS e filtragem
não foram isolados para determinar sua causa. Brave não foi o único cliente a
funcionar. O transporte do SDK já usa HTTPX; trocar o transporte por um browser
não decorre deste diagnóstico. O 404 se aplica apenas aos caminhos verificados,
sem estabelecer ausência de toda documentação ou API.

## O método dos projetos externos

O [relatório de ebinexpy](ebinexpy-diagnostic-review.md) e a
[revisão de bexa](bexa-diagnostic-review.md) fixam commits, arquivos, linhas,
proveniência e limites. `bexa` depende de `ebinexpy` e chama seu `place_order`;
não contém uma segunda implementação independente do protocolo.

O fluxo encontrado combina pesquisa do cliente web, fixtures, testes offline
por camada e uma suíte demo com opt-in. A existência do teste e checkboxes de
aceitação não demonstra sua execução nem validade para o servidor atual.

Os dois scripts de pesquisa referenciados no manifesto histórico também não
foram encontrados por nome em `C:/Users/Felipe/dev`. O usuário confirmou não ter
outra cópia ou relatório sanitizado. Sua implementação permanece indisponível;
não foi reconstruída a partir dos nomes dos comandos.

| Diferença concreta | Consequência para este SDK |
| --- | --- |
| Payload externo omite `interactionProof` e `clientOrderID` | Não resolve aquisição de autorização nem identidade durável; não prova aceitação ou rejeição atual. |
| Ready externo após CONNECTED e envio de SUBSCRIBE | Não substitui receipts, handshake, relógio e prontidão discriminada. |
| `candleEndTime` externo usa a próxima fronteira | Difere um minuto, em M1, do término registrado para entrada na próxima vela no cliente ativo. Precisa de validação antes de qualquer adoção. |
| Confirmação unitária produzida por supervisor falso | Exercita lógica local; não é aceitação autoritativa do broker. |
| Código inspecionado de julho de 2026 | É referência histórica; nossa coleta atual é de novembro. |

O exemplo temporal é verificável sem operação: às 12:34:10, M1, o cálculo externo
produz término 12:35:00; o contrato observado para entrada na próxima vela termina
12:36:00. Isso compara cálculos, sem presumir como o servidor trataria o payload.

## Aplicação ao problema atual

O método útil é diagnosticar uma etapa por vez e registrar evidência nativa
separada dos testes sintéticos. Esse método já está aplicado ao SDK: login,
identidade TEST, histórico, candles, heartbeat, receipts e retomada têm seus
próprios relatórios. A observação contínua e o restart em outro processo são
validações separadas, descritas em [homologação de consultas](../query-homologation.md).

Para execução, permanece aberta a pergunta concreta: qual contrato suportado
autoriza um cliente nativo no caminho atual? A presença do campo na UI e sua
ausência no código histórico não respondem à pergunta. O design aprovado exige
esse marco antes do envio; a comparação não muda o requisito nem libera
`orders.place`. Não foram fabricadas provas, reutilizados dados do navegador ou
enviadas ordens para testar a omissão.

As etapas e limitações atuais ficam no
[relatório de implementação](../implementation-report.md).
