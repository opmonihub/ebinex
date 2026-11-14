# Relógio do broker e prazo fixo M1

`_broker_clock.BrokerClock` é um componente interno puro. Recebe `ClientConfig` e
o mesmo contrato de clock injetável do contexto (`monotonic()` e `utcnow()`). Não
abre conexão, consulta endpoint ou transforma o relógio local em evidência do
broker. A aquisição de uma fonte autoritativa e sua integração à prontidão ainda
são responsabilidades do supervisor.

## Amostra e validade

`record_sample(server_time, sent_at=..., received_at=..., wall_received_at=...)`
recebe um timestamp autoritativo com fuso, instantes monotônicos de envio/recepção
e o relógio de parede capturado **na recepção**, mesmo quando o processamento for
posterior. O chamador deve verificar que o timestamp foi produzido dentro dessa
troca e que sua precisão é adequada ao budget; um horário de UI, arquivo, payload
antigo ou relógio local não constitui fonte válida.

O timestamp do broker é ancorado no ponto médio `sent_at + RTT/2`, com incerteza
`RTT/2`. `BrokerClockEstimate.server_time` e `.monotonic_at` são essa âncora;
`.sampled_at` é o horário local correspondente ao ponto médio, normalizado para
UTC. O snapshot é imutável. `now()` avança a âncora pela diferença monotônica,
independentemente do desvio absoluto entre broker e relógio local.

`snapshot()` retorna a âncora somente enquanto utilizável; `ready` informa a mesma
validade. A idade é `clock.monotonic() - snapshot.monotonic_at`. O TTL começa na
âncora, incluindo trânsito e atraso de processamento, e expira em igualdade com
`clock_sample_ttl`. RTT/2 acima de `clock_uncertainty_budget`, amostra ausente,
tempo não finito, atraso negativo/impossível e regressão monotônica bloqueiam seu
uso. Entradas inválidas produzem `BrokerClockUnavailableError`, um erro interno
tipado de ordem, com mensagem sem eco dos valores recebidos.

O componente compara o avanço de parede com o monotônico desde a recepção. Uma
diferença maior que `clock_uncertainty_budget` invalida a amostra, assim como TTL
vencido ou incerteza excessiva. A tolerância evita tratar o pequeno intervalo de
leitura dos dois relógios como salto. A validade não revive quando o relógio de
parede volta ao valor anterior: é necessária nova amostra autoritativa.
`invalidate()` permite retirar a validade explicitamente em troca de conexão ou
contexto. O supervisor deve consultar `ready` no preflight; guardar um booleano
permanente não verifica o lease.

## Deadline e próxima vela

`deadline(timing=None)` deve ser chamado **uma única vez no recebimento** do sinal.
Exige amostra válida, deriva a próxima fronteira M1 em UTC e retorna um
`EntryDeadline` imutável. Se a incerteza atravessar uma fronteira de minuto, o alvo
é ambíguo e a entrada é rejeitada. Com `OrderTiming`, `entry_at` precisa coincidir
exatamente com a próxima vela estimada; alvo passado ou distante é rejeitado.
Sem timing, gera identidade interna opaca; a identidade fica fora do repr.

O fechamento é o menor entre `entry_at - entry_cutoff` e `valid_until`, quando
fornecido. Dele são descontados `transport_budget` e a incerteza da amostra.
O intervalo restante é convertido uma única vez para `expires_at` monotônico.
Janela já encerrada produz `OrderDeadlineError`, sem avançar para outra vela.
Configuração não permite cutoff abaixo de 5 segundos nem budget não positivo.

`EntryDeadline.remaining(clock)` e `.expired(clock)` consultam exclusivamente o
relógio monotônico. Saltos de parede e novas amostras não estendem o prazo nem
alteram `entry_at`. O consumidor deve preservar este objeto durante a espera,
revalidar a fonte antes do dispatch e nunca recriar o deadline de uma tentativa
para prolongá-la. Ao atingir `expires_at`, não pode começar publicação.

Esse prazo local não garante recepção ou aceitação tempestiva no servidor. Este
componente não implementa preflight completo, fila, envio, reconciliação ou
garantia de execução na vela pretendida; nenhuma ordem é enviada pelos testes.
