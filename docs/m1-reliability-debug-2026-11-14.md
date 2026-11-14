# Diagnóstico técnico M1 — 14/11/2026

O objetivo é validar envio, aceite, liquidação, correlação, recuperação e
persistência na conta TEST. O resultado financeiro não decide a aprovação.
Esta investigação continua o [teste de carga](m1-load-results-2026-11-14.md).

**Fechamento nativo:** 50 tentativas autorizadas foram iniciadas, com 31 ordens
aceitas e finalmente conferidas em estado terminal; 19 identidades anteriores
à correção de concorrência permanecem UNKNOWN. Após essa correção, 25/25 foram
aceitas e conferidas, uma delas em reobservação após falha de journal. As últimas
15 passaram sem erros técnicos. O critério original de 50 confirmações sem
falhas não foi atingido; não houve tentativas adicionais para completá-lo.

## Correções de observabilidade

O harness não acompanhava respostas de execução que o parser de ordens não
reconhecia. Esses eventos podiam desaparecer no encerramento. O novo observador
acompanha o leitor existente até o socket parar, mantém o handler original e
grava apenas projeções fixas e sanitizadas. Cancelamento e respostas tardias têm
regressões offline. Overflow é explícito e bloqueia novos envios.

O executor também aceita limites menores explícitos para comparação. A proteção
contra replay examina todas as 50 identidades da rodada, mesmo quando o total
solicitado é reduzido. Nenhum UNKNOWN anterior é reenviado ou apagado.

## Evidência nativa da comparação

| Rodada independente | Tentativas | Aceitas | Terminais conferidas | UNKNOWN |
| --- | ---: | ---: | ---: | ---: |
| Isolada `isolated-01` | 1 | 1 | 1 | 0 |
| Concorrente `concurrent-01` | 2 | 1 | 1 | 1 |
| Concorrente `concurrent-02` | 2 | 2 | 2 | 0 |
| Carga antes da correção `load-02` | 10 | 1 | 1 | 9 |
| Fila corrigida `serialized-01` | 10 | 10 | 10* | 0 |
| Bloqueios completos `serialized-02` | 15 | 15 | 15 | 0 |

\* Nove conferidas durante a execução e uma após reconciliação sem novo envio.
A carga inicial, documentada separadamente, acrescenta dez tentativas, uma
confirmação e nove UNKNOWN aos totais desta tabela.

Na isolada, `place` levou 336 ms; o contador do SDK mediu 110 ms entre envio e
aceite. O ciclo completo levou 113.361,789 ms, incluindo espera pela agenda M1.
Identidade, intenção, conta TEST e duração de 60 segundos foram conferidas no
histórico anterior à mistura com o cache.

Na primeira comparação concorrente, a chamada aceita levou 973,951 ms; a outra
encerrou `place` em 31.146,440 ms como `submission_unknown`. Um evento de erro
não correlacionado chegou ao canal execute durante os envios, sem categoria
reconhecida pelo observador inicial. Isso comprova a necessidade do diagnóstico,
mas não identifica qual tentativa gerou o evento nem declara rejeição definitiva.

O observador foi ampliado para classificar envelopes com texto em data/payload e
outros campos conhecidos. Publica somente categorias e tipos fixos de campos;
não grava nomes desconhecidos, mensagens ou payloads. Códigos HTTP só são inferidos
de code/errorCode, sem interpretar números arbitrários como status.

A segunda comparação concorrente confirmou duas ordens no histórico, sem erros.
As chamadas place levaram 514,934 e 1.868,160 ms. Os dois ciclos completos
levaram 96.715,093 e 97.019,425 ms, incluindo a espera pela agenda. A diferença
entre as duas comparações demonstra intermitência; não comprova causa ou correção
do caminho de execução. Até aqui foram 15 novas tentativas do orçamento de 50:
dez da carga original e cinco das comparações, com cinco confirmações e dez UNKNOWN.

O lote maior reproduziu nove eventos de erro com `concurrency_hint`, todos sem
correlação de ID, e uma ordem aceita e conferida. O formato observado contém
event e payload objeto; só tipos e categoria foram persistidos. A associação
temporal e o padrão de aceites sustentam serializar a transação de submissão,
mas não tornam esses erros prova de rejeição das nove identidades UNKNOWN.
Antes da correção, o acumulado era 25 tentativas, seis confirmadas e 19 UNKNOWN.

## Correção no coordenador do SDK

O lock do transporte serializava somente a escrita. O coordenador agora mantém
uma fila de admissão até o aceite autoritativo da ordem anterior. Obtém cotação
após a admissão e mantém todos os preflights, deadline, identidades e journal.
A liquidação continua sendo acompanhada em paralelo. Nenhum atraso fixo foi
inventado e nenhuma ordem ambígua foi repetida.

Ambiguidade ou erro de agenda invalida os participantes já na fila; os não
publicados ficam NOT_SENT. Erro de leitura/gravação do journal bloqueia o cliente,
inclusive quando ocorre na persistência de cancelamento. A condição é conferida
novamente antes dos bytes. Recuperação nesse cliente não remove o bloqueio.

Oito regressões offline reproduziram as falhas antes das mudanças e passaram
após elas, incluindo falha de outro participante durante o preparo de uma ordem
já admitida. A revisão independente confirmou os dois caminhos de storage
corrigidos. A suíte afetada passou com 128 testes; Ruff e MyPy também passaram.

## Primeira validação da fila corrigida

Dez chamadas concorrentes produziram dez aceites, dez liquidações nos contadores
do SDK e zero eventos de erro de concorrência. O relatório conferiu nove ordens
e parou antes das 15 posições restantes: uma gravação do journal falhou durante
reconciliação de uma ordem PENDING. A posição permaneceu identificada; nenhum
novo envio foi feito para substituí-la. Essa rodada não foi aprovada.

A causa original dessa falha de armazenamento não pode ser recuperada do log:
o wrapper anterior descartava categoria e código nativo. Foram adicionados
reason, native_code e native_code_domain a StorageError; o relatório permite
somente categorias fixas e códigos numéricos. A troca atômica Windows agora
preserva o código da API antes da sanitização. Não há retry de ordens ou de
armazenamento e nenhuma verificação de permissões foi relaxada.

Também foi fechado o bloqueio após erro de journal na ingestão/reconciliação.
Uma regressão reproduziu que esse caminho antes permitia novo envio. Outra
reproduziu fuga do bloqueio por início tardio de uma tarefa; a época de admissão
agora é fixada na entrada de place. Os dez casos de fila passaram offline.

A reobservação da mesma rodada revalidou sessão/journal e confirmou as dez
identidades no histórico com **zero novos dispatches**. Não substitui o relatório
original nem remove seu erro de armazenamento. A causa daquele erro continua
aberta; quinze novas tentativas independentes usam os bloqueios completos e os
novos campos diagnósticos.

## Validação final e latências

`serialized-02` concluiu lotes de dez e cinco, com 15 dispatches, 15 aceites,
15 liquidações e 15 conferências exatas. Houve zero UNKNOWN, deadlines expirados,
recusas e falhas de cleanup. As 250 amostras de prontidão permaneceram prontas,
sem mudança de geração. Das 118 respostas projetadas, nenhuma foi evento de erro;
a fila do observador não teve overflow. Todos os clientes foram encerrados.

| Etapa de place | Amostras | p50 (ms) | p95 (ms) | Máxima (ms) |
| --- | ---: | ---: | ---: | ---: |
| Antes da fila de admissão | 25 | 31.054,679 | 31.594,862 | 31.653,548 |
| Após a fila de admissão | 25 | 3.070,194 | 10.764,190 | 11.251,451 |
| Versão final, bloqueios completos | 15 | 3.070,194 | 11.251,451 | 11.251,451 |

Na versão final, reconciliação teve p50 225,360 ms e p95/máximo 426,140 ms;
o ciclo completo teve p50 120.043,893 ms e p95/máximo 120.667,263 ms. Os quinze
resultados incluem a espera pela entrada e liquidação M1. Place inclui fila,
HTTP, cotação, persistência e aceite; não representa somente tempo de rede.

Os percentis usam amostras individuais e nearest-rank; com quinze amostras,
p95 coincide com o máximo. O consolidado conserva latências originais, inclusive
chamadas encerradas com erro; a reconciliação posterior não reescreve essas
amostras. Nenhuma latência de última amostra do SDK foi tratada como percentil.

| Prioridade | Problema | Situação |
| --- | --- | --- |
| P1 | Sobreposição entre publicação e aceite | Fila no SDK corrigida; 25/25 aceites e confirmações posteriores |
| P1 | Falha de journal não bloqueava todas as rotas de envio | Bloqueio e regressões corrigidos; causa da falha nativa original ainda indeterminada |
| P1 | Respostas desconhecidas e tardias desapareciam dos logs | Observador sanitizado e encerramento corrigidos |
| P2 | 19 tentativas antigas sem correlação autoritativa | Preservadas UNKNOWN, sem replay; erros sem ID não provam rejeição |

Uma identidade UNKNOWN ainda anterior à carga permanece isolada e não integra
as 50 tentativas acima. A última rodada limpa de quinze é uma evidência limitada,
sem certificar uma nova carga limpa de cinquenta nem resolver o erro de I/O original.

## Checks finais do repositório

- `uv sync --locked`: passou, 31 pacotes conferidos.
- `uv run --locked pytest -q`: **965 passaram, 3 ignorados**, em 147,47 s.
  Dois skips correspondem à criação de symlinks indisponível no Windows deste
  ambiente; o terceiro exige opt-in de integração nativa. A suíte ficou offline.
- `uv run --locked ruff check .`: passou.
- `uv run --locked ruff format --check .`: passou, 172 arquivos.
- `uv run --locked mypy`: passou, 53 fontes.
- `uv run --locked python examples/inspect_scaffold.py`: passou, sem conexão.
- `uv run --locked python -m build`: sdist e wheel gerados com sucesso.
- Revisão independente: achados de storage corrigidos, sem bloqueador nos deltas
  de admissão, sanitização e preservação de códigos nativos.

O consolidado foi recalculado dos relatórios originais e conferido por uma
segunda soma: 50 iniciadas/dispatches observados, 31 aceitas, 19 UNKNOWN e
31 confirmações após a reobservação. Foram zero envios na reobservação.

## Arquivos locais

- [Relatório isolado](../logs/m1-load/20261114-debug-isolated-01.json)
- [Eventos isolados](../logs/m1-load/20261114-debug-isolated-01.jsonl)
- [Primeira comparação concorrente](../logs/m1-load/20261114-debug-concurrent-01.json)
- [Eventos da primeira comparação](../logs/m1-load/20261114-debug-concurrent-01.jsonl)
- [Segunda comparação concorrente](../logs/m1-load/20261114-debug-concurrent-02.json)
- [Eventos da segunda comparação](../logs/m1-load/20261114-debug-concurrent-02.jsonl)
- [Carga antes da correção](../logs/m1-load/20261114-debug-load-02.json)
- [Eventos com indícios de concorrência](../logs/m1-load/20261114-debug-load-02.jsonl)
- [Primeira validação da fila corrigida](../logs/m1-load/20261114-debug-serialized-01.json)
- [Eventos dessa validação](../logs/m1-load/20261114-debug-serialized-01.jsonl)
- [Reobservação sem novos envios](../logs/m1-load/20261114-debug-serialized-01-reconcile.json)
- [Validação final das quinze tentativas](../logs/m1-load/20261114-debug-serialized-02.json)
- [Eventos da validação final](../logs/m1-load/20261114-debug-serialized-02.jsonl)
- [Consolidado com percentis por tentativa](../logs/m1-load/20261114-technical-summary.json)

Os arquivos sanitizados ficam fora do versionamento. As evidências não permitem
declarar rejeição definitiva por identidade, limite exato do servidor ou uma
garantia geral de confiabilidade.
