# Revisão independente do wire TEST OPTION/M1

Revisão somente leitura da Task 1 em 2026-11-14, antes da integração final da
Task 2. Escopo: configuração, prontidão, contexto, `_order_wire.py`, testes
focais e `docs/order-wire.md`. Nenhum login, acesso ao broker ou envio foi feito.
Não é uma aprovação do coordenador de execução ou da concorrência da Task 2.

## Resultado

Não identifiquei bloqueador nos interfaces da Task 1 para o contrato observado.
Há uma inconsistência concreta no parser de histórico preexistente, relevante
à recuperação de uma agenda aceita não verificável, descrita abaixo.

O opt-in é booleano estrito e desabilitado por padrão. A autorização do contexto
exige sessão não expirada com token não vazio, configuração TEST, conta TEST e
contexto não fechado; os demais requisitos de `orders_ready` continuam separados.
`proof_available` não é artificialmente ativado. O motivo legado
`proof_unavailable` é explicado como indisponibilidade de autorização, sem alegar
que o servidor exige prova de navegador. A compatibilidade desse campo não
substitui as verificações efetivas do publisher, que pertencem à Task 2.

O builder exige OPTION/M1, investimento Decimal inteiro positivo, alvo aware
alinhado ao minuto UTC e preço positivo cuja serialização numérica preserve a
representação decimal. Constrói término em alvo + 60 segundos, invest em string,
CALL/PUT como BULL/BEAR, asset USDT validado pelo array bruto de `/parameters`,
e nenhum `interactionProof`. O rótulo USD de apresentação do saldo não participa
da escolha do asset. Os helpers não fazem I/O.

A projeção valida conta/contexto/status/IDs e mantém somente campos permitidos,
com `raw` vazio. ACK no topo e evento TEST aninhado são distinguidos. O preço
recebido é validado sem entrar na intenção canônica (`request.price=None`),
coerente com o histórico. Datas não alinhadas e duração inteira diferente de
60 segundos agora preservam a ordem real para o executor diagnosticar a agenda;
alvo pretendido continua estrito. Ausência de agenda não vira sucesso.

Esses contratos estão coerentes com a amostra TEST aceita sem prova. Não
demonstram suporte oficial, universal ou REAL. Eventos de erro sem contrato
autoritativo não são convertidos em rejeição.

## Achado: divergência entre evento e histórico de duração fracionária

Prioridade média, integração de recuperação. Em
`services/_order_wire.py:136`, uma duração positiva de 0,5 segundo preserva
identidade e início, com `accepted_duration=None`. Em
`services/_history.py:78`, a mesma linha é rejeitada como duração não inteira;
`parse_history` lança `TransportError` para a página toda. Portanto, a política
documentada de preservar agenda não verificável não é uniforme entre canais.
Se o evento se perder, esse registro não pode ser recuperado por histórico como
ordem aceita com agenda não verificada. Nenhum reenvio é autorizado por isso.

Reprodutor offline executado uma vez: objeto sintético com IDs, conta TEST,
OPTION/M1, PENDING, BULL, investimento 1, início
`2026-11-14T12:00:00.100000+00:00` e término
`2026-11-14T12:00:00.600000+00:00`. Resultado observado:

```text
parse_order_event: identidade preservada, accepted_duration=None
parse_history([mesma_linha]): TransportError
```

Sugestão: alinhar a projeção de agenda positiva não representável entre evento
e histórico, preservando identidade e dados autoritativos disponíveis, sem
relaxar a construção de novas ordens M1. Acrescentar regressão do caminho de
histórico perdido/recuperado. Não foi alterado runtime nesta revisão.

## Evidência e limites

Foram lidos os testes focais e as correções de preço canônico e agenda recebida.
Não repeti a suíte ampla: apenas o reprodutor acima foi executado. A verificação
integrada final, o publisher e a Task 2 precisam de revisão própria.

SHA256 dos arquivos no momento da revisão:

- `_order_wire.py`: `341d79835865a42c24f615b3659c924b98af0ddf9b58799123537937515aa5e9`.
- `_history.py`: `30021f40ab222f043396d190e54a574aacb92847af695adcb9e56bfa83cd93d2`.

Arquivos podem mudar durante a integração concorrente; esses hashes delimitam
o achado, sem substituir nova verificação após correções.
