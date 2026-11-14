# Decisão proposta: teste nativo de uma ordem demo

Estado: preparação de experimento autorizado pelo pedido explícito do usuário
para realizar ordens efetivas na conta demo e priorizar esse resultado.

O usuário priorizou uma operação efetiva pelo SDK na conta demo. Login e feed
funcionando não comprovam esse objetivo. O cliente público atual envia
`interactionProof`; o ebinexpy histórico omite o campo. Nenhum dos fatos demonstra
aceitação ou rejeição atual pelo servidor quando ele falta.

## Teste concreto

Preparar e revisar um harness manual separado dos testes automáticos e do método
público `orders.place`, que continua pendente. O harness usa o cliente, conexão,
codecs, transporte, modelos, armazenamento protegido e histórico deste SDK.
Não envia pela interface nem executa código dos repositórios externos.

Limite proposto pelo implementador: **uma única publicação, TEST, BTCUSDX,
OPTION/M1, BULL, investimento 1**. Não existe segunda tentativa automática ou
mudança de ativo/valor para obter sucesso. A entrada pretendida é a próxima vela
com o término calculado pelo contrato atual, nunca a fórmula histórica divergente.

O experimento omite `interactionProof` por completo para verificar o contrato.
Não fornece string vazia como prova, não fabrica telemetria, não extrai estado de
browser e não contorna CAPTCHA/2FA. Uma resposta de desafio encerra o teste.

## Condições antes de qualquer byte de ordem

- Opt-ins distintos de operação demo e de contrato ainda não verificado, com
  ativo, ambiente, valor e quantidade explícitos na CLI.
- TEST confirmado no servidor; inventário/OPTION/M1 elegível e saldo suficiente.
- Conta e geração fixadas; relógio fresco; preço público recente e validado.
- Prazo revalidado após awaits: pelo menos cinco segundos antes da entrada,
  descontando orçamento de transporte e incerteza do relógio.
- Uma identidade de tentativa persistente. Journal cifrado gravado e relido como
  DISPATCHING antes do único envio; falha ao gravar impede publicação.
- Tentativa anterior impede nova publicação, inclusive após reinício; erro,
  cancelamento ou timeout ambíguo preserva UNKNOWN e os arquivos protegidos.

O supervisor mantém sua allowlist de consultas. O harness usa explicitamente o
transporte WebSocket do SDK para esse experimento, com os codecs do SDK e os
controles acima. Isso não altera `orders_ready`, não libera o método público e
não representa habilitação geral do envio de ordens.

## Resultado e limite da conclusão

Registrar somente projeções sanitizadas. Aceitação requer vínculo exato ao
`clientOrderId` criado, broker ID e conta esperada. RECEIPT não significa ordem
aceita. Acompanhar o registro real até liquidação e conferir horário/duração
aceitos contra o alvo. Não inferir resultado por preço nem correlacionar apenas
por ativo, valor ou horário. Ausência de confirmação permanece inconclusiva.

Aceitação sem prova demonstraria apenas que esse comando TEST foi aceito nessa
execução. Não provaria suporte oficial, comportamento REAL, estabilidade futura,
validade universal da omissão, idempotência do servidor ou conclusão da API
pública de ordens. Rejeição sem código/vínculo autoritativo também não permite
atribuir a causa à prova. O design de produção será revisto a partir dos fatos.

## Exceção necessária

O [design aprovado](../../openspec/changes/implement-option-m1-continuous-session/design.md)
exige aquisição nativa suportada de autorização antes de liberar envio. O teste
proposto verifica justamente uma hipótese ainda não estabelecida e, portanto,
é tratado como uma exceção restrita a esta única execução manual, seguindo a
instrução posterior do usuário de testar ordens demo. A escolha de omitir o campo
é do implementador e foi anunciada ao usuário; não se atribui ao usuário uma
afirmação de que o servidor dispense prova. O teste fica separado da API pública.
As tarefas 8.2, publicação de produção e homologação geral permanecem abertas.

Não foi enviada ordem por este documento. Antes da execução, o harness deve ter
revisão independente e testes offline dos bloqueios e da publicação única.
