# Resultado do teste de carga M1 — 14/11/2026

Este arquivo preserva a carga inicial. A [retomada técnica](m1-reliability-debug-2026-11-14.md)
concluiu o orçamento total de 50 tentativas: 31 confirmadas e 19 UNKNOWN anteriores
à correção. Documenta as mudanças no SDK, os 25 aceites posteriores e a última
rodada de quinze sem falhas técnicas, além da investigação de armazenamento.

O executor e seus logs foram implementados e validados offline. Após a instrução
explícita para prosseguir com novos sinais independentes, a rodada enviou o
primeiro lote TEST de dez tentativas. **Uma ordem ETHUSDX/M1 foi confirmada e
liquidada como WIN; nove permanecem UNKNOWN. As outras 40 não foram enviadas.**
O teste de carga foi reprovado; a causa das nove ausências de confirmação ainda
não foi determinada.

## Evidência nativa

Rodada `m1-load-20261114-01`, execução efetiva iniciada em 14/11/2026 às 16:54 UTC:

| Indicador | Resultado |
| --- | --- |
| Planejadas | 50 |
| Iniciadas / dispatches observados | 10 / 10 |
| Aceitas / terminais / confirmadas | 1 / 1 / 1 |
| UNKNOWN da rodada atual | 9 |
| Não iniciadas | 40 |
| Conta TEST confirmada | Sim |
| Sessão inicial conectada | 1.551 ms |
| Rodada aprovada | Não |
| Motivo | 9 `submission_unknown` e 9 reconciliações inconclusivas |
| Cliente desconectado | Sim |

O primeiro lote fixou entrada às **16:56 UTC / 13:56 de Brasília**, com término
às **16:57 UTC / 13:57 de Brasília**. As dez identidades foram novas e estáveis:
cinco BTCUSDX e cinco ETHUSDX CALL, investimento de 1 unidade TEST cada.
Somente a posição 10, ETHUSDX, teve aceite, estado terminal WIN, identidade exata
e agenda de 60 segundos confirmados. As posições 1–9 preservaram UNKNOWN; nenhuma
foi repetida ou substituída. O fato de a última posição ter sido a única
confirmada é um padrão observado, não uma conclusão sobre a causa.

A consulta somente leitura às 16:58 UTC examinou uma página completa de 86
registros M1 para BTCUSDX/ETHUSDX. Encontrou somente uma ordem com a agenda da
rodada: a ETHUSDX já confirmada. Cada uma das nove UNKNOWN teve zero
correspondências pelos IDs exatos. O journal continuou com nove UNKNOWN e um
TERMINAL da carga atual. A consulta não enviou ordens novas.

**Prioridade alta:** investigar o caminho concorrente de publicação/aceite e as
respostas de execução que não resultaram em ordens correlacionadas. Dez retornos
locais de envio não comprovaram dez aceites. Os registros não permitem afirmar
que as nove tentativas foram rejeitadas, perdidas ou sequer aceitas pelo servidor.
Instrumentar metadados sanitizados de rejeições e eventos não correlacionados é
o próximo passo para separar limitação do servidor, contrato de resposta e
falha de integração; nenhum desses motivos foi comprovado nesta amostra.

As nove chamadas inconclusivas levaram aproximadamente 31 segundos até encerrar
o acompanhamento de aceite. Para as dez chamadas `place`, p50 foi **31.363,603 ms**,
p95/máximo **31.653,548 ms**, com dez amostras. A chamada aceita levou
**1.021,525 ms**; seu acompanhamento de resultado levou **117.969,264 ms**,
incluindo a espera pela entrada e liquidação. Essas são latências do fluxo SDK,
não medições puras de rede. Houve zero deadlines expirados e zero falhas de cleanup
nos diagnósticos desta execução.

Na primeira tentativa de execução, às 16:22 UTC, houve zero envios por um UNKNOWN
anterior BTCUSDX/M1 com alvo às 12:01 UTC. A consulta das 16:24 UTC preservou esse
UNKNOWN. Após a instrução do usuário para prosseguir, `--allow-prior-unknown`
isolou essa identidade antiga sem apagá-la, alterá-la ou repeti-la, como já permite
o contrato do SDK para sinais independentes. O opt-in não libera repetição de
tentativas da própria rodada nem ignora novos UNKNOWN.

## Arquivos de diagnóstico

- [Relatório da execução efetiva](../logs/m1-load/20261114-01-execution.json)
- [Eventos incrementais da execução](../logs/m1-load/20261114-01-execution.jsonl)
- [Diagnóstico posterior somente leitura](../logs/m1-load/20261114-01-diagnosis.json)
- [Primeira execução bloqueada, zero envios](../logs/m1-load/20261114-01-result.json)
- [Conferência das pendências anteriores](../logs/m1-load/20261114-01-blockers.json)
- [Eventos da conferência](../logs/m1-load/20261114-01-blockers.jsonl)
- [Preview sem envio](../logs/m1-load/20261114-01-preview.json)

Esses arquivos locais são sanitizados e ignorados pelo Git. O journal e a chave
permaneceram protegidos e não fazem parte dos relatórios. O diagnóstico não
exibiu credenciais, tokens, IDs privados ou mensagens brutas.

## Implementação e validação

O novo executor manual preserva o harness anterior de duas ordens e os contratos
do SDK. Usa identidades estáveis, observação sem replay, gravações serializadas
com fsync e checkpoints atômicos. Falhas conclusivas isoladas podem continuar;
ambiguidade e perda das proteções bloqueiam novos envios.

A revisão corrigiu quatro riscos no próprio harness: exigir fatos históricos
anteriores à mistura com o cache; reprovar falhas de cleanup registradas pelo
SDK; impedir que uma reobservação certifique uma execução antiga sem erros; e
continuar observando ordens conhecidas mesmo após falha de leitura do journal.

Validação executada com a resolução de `uv.lock`:

- `uv sync --locked`: passou.
- `uv run --locked pytest -q`: **936 passaram, 3 ignorados**, em 125,63 segundos.
  Dois skips são limitações de symlinks do Windows; o terceiro é integração
  real sem opt-in.
- Ruff lint e formatação: passaram.
- MyPy estrito: passou, 52 arquivos de código.
- Exemplo offline e build sdist/wheel: passaram.
- Preview manual: 50 planejadas e zero iniciadas, sem acesso à sessão ou rede.
- Revisão independente: quatro achados importantes corrigidos; confirmação
  pontual sem bloqueador remanescente nos quatro caminhos. O opt-in posterior
  também foi revisado, com prevenção de replay preservada.

Os testes offline incluem 50 chamadas de execução pela API pública contra
HTTP/WebSocket sintéticos e journal cifrado real. Esses resultados **não são
operações na corretora** e não substituem o resultado nativo reprovado sob carga.

O [roteiro de uso](m1-load-test.md) documenta os limites e o formato das saídas.
