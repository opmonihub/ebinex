# Teste manual de carga TEST/OPTION/M1

[Índice](README.md) · [API](api-reference.md) · [Cobertura](protocol/coverage.md)

O executor `tools/native_m1_load_probe.py` observa no máximo 50 tentativas pela
API pública do SDK. São cinco lotes sequenciais de dez chamadas concorrentes,
alternando cinco BTCUSDX e cinco ETHUSDX CALL por lote, investimento de 1 unidade
TEST. O próximo lote começa após acompanhar e conferir o anterior. Não há
estratégia de investimento nem operação REAL neste roteiro.

Para diagnóstico menor, `--max-orders` aceita de 1 a 50 tentativas e
`--batch-size` de 1 a 10, sem ultrapassar o total escolhido. Os exemplos de carga
usam 50/10; uma rodada de 1/1 ou 2/2 mede somente esse recorte. Investimento,
conta TEST, agenda M1 e proteções permanecem obrigatórios.

## Preparação e preview

Use uma sessão TEST e journal protegidos já provisionados, com chave externa e
permissões conforme [protected-storage.md](protected-storage.md). Não copie,
apague ou recrie o journal para contornar uma tentativa inconclusiva.
Os caminhos deste exemplo são fictícios. A chave não é criada pelo executor.

```powershell
uv sync --locked
uv run python tools/native_m1_load_probe.py --live-demo-orders --environment TEST --investment 1 --max-orders 50 --batch-size 10 --run-id m1-demo-001 --data-directory C:\PrivateData\ebinex --key-file C:\SecureKeys\ebinex.storage-key --report logs/m1-load/preview.json --events logs/m1-load/preview.jsonl --preview
```

O preview cria somente saídas sanitizadas, sem rede, prompts, leitura de chave ou
criação de armazenamento protegido. Arquivos existentes nunca são sobrescritos.
Use saídas diferentes para a execução; valide que o preview mostra 50 posições
planejadas e zero iniciadas.

## Execução explicitamente autorizada

```powershell
uv run python tools/native_m1_load_probe.py --live-demo-orders --environment TEST --investment 1 --max-orders 50 --batch-size 10 --run-id m1-demo-001 --data-directory C:\PrivateData\ebinex --key-file C:\SecureKeys\ebinex.storage-key --report logs/m1-load/result.json --events logs/m1-load/events.jsonl --no-prompt
```

`--no-prompt` exige sessão protegida restaurável e validada no servidor. Sem essa
flag, em terminal interativo, credenciais podem ser solicitadas por entrada
oculta se a autenticação for necessária. Nunca forneça credenciais por argumentos,
arquivos `.env` ou logs. Armazenamento inválido/adulterado não autoriza fallback;
CAPTCHA e 2FA exigem intervenção e não são contornados.

O relógio nativo fixa uma única próxima abertura M1 por lote, com a mesma margem
de preparação do executor anterior. Permanecem ativos cutoff, preflight e
persistência antes dos bytes do SDK. Não há injeção de falhas ou reconexão
forçada. Recuperações espontâneas aparecem nas amostras de prontidão.

## Limites, falhas e retomada

Prontidão tem orçamento de 30 segundos; preparação do alvo, 70; acompanhamento
de resultado por ordem aceita, 150; cada reconciliação explícita, 10. O polling
de resultado usa intervalo de dois segundos e até 100 polls. Há no máximo dez
tentativas simultâneas, respeitando o limite padrão do SDK.

Uma falha isolada só permite continuar quando o journal comprova `NOT_SENT`.
`OrderError` isoladamente não prova ausência de envio. Ambiguidade, falta de
resultado terminal, perda da confirmação TEST, divergência de agenda e falha
de armazenamento/log bloqueiam novos envios. Tentativas já em voo continuam
sendo observadas dentro dos orçamentos. Falhas não são substituídas para completar
50 confirmações. WIN, LOSE e demais resultados terminais não são falhas técnicas.

O identificador público `--run-id` determina identidades estáveis privadas para
as 50 posições. Se qualquer uma já estiver no journal, a rodada passa a somente
observação/reconciliação, sem iniciar posições ausentes. Para essa observação,
reutilize o mesmo run-id com novos caminhos de saída. Uma queda antes do primeiro
registro não implica envio: o SDK exige journal durável antes dos bytes.
Não escolha outro run-id para repetir uma ordem ambígua.

Se o usuário autorizar explicitamente uma nova carga independente, a flag
`--allow-prior-unknown` permite preservar tentativas UNKNOWN de outras rodadas
e enviar somente as novas identidades. Essa é a política já suportada pelo SDK
para sinais independentes. A flag não repete, resolve ou remove a tentativa
antiga, não libera INTENDED/DISPATCHING/ACCEPTED antigos e não permite completar
uma rodada parcialmente registrada. Um UNKNOWN na própria carga continua
bloqueando os próximos envios. O relatório registra esse opt-in e a quantidade
de pendências antigas isoladas.

## Evidências e interpretação

O JSONL é incremental, serializado, com flush/fsync por evento. O JSON usa
checkpoint atômico. Prontidão é amostrada a cada segundo. Os arquivos preservam
posição, lote, símbolo, direção, horários UTC, tempos monotônicos relativos,
etapa, categoria fixa de erro e local de código relativo ao repositório.
Não incluem credenciais, mensagens brutas, payloads, IDs privados ou variáveis
locais. A falha de escrita bloqueia novas tentativas; o último checkpoint válido
e o journal continuam sendo as evidências disponíveis. Uma última linha JSONL
incompleta após encerramento abrupto não comprova uma transição concluída.

O observador de respostas usa o leitor realtime existente e permanece ativo até
o encerramento do socket. Registra apenas categorias fixas, estado conhecido,
código HTTP de erro e posição local quando correlacionável. Hints de limite,
duplicidade ou saldo são indícios diagnósticos, sem declarar rejeição definitiva
nem autorizar reenvio. A fila limitada a 256 projeções bloqueia novos envios se
houver overflow. Mensagens e payloads brutos não são persistidos.

As contagens distinguem planejadas, iniciadas, aceitas, terminais, confirmadas,
NOT_SENT, UNKNOWN e não iniciadas. `dispatches_observed` é o contador observado
do SDK: UNKNOWN pode ter enviado bytes sem incrementá-lo. Não interprete esse
contador como número garantido de publicações no servidor.

Latências de `place`, resultado, reconciliação e tentativa inteira usam amostras
individuais, com contagem, p50/p95 por nearest-rank e máximo. Incluem custos locais
e do journal; não são medições puras de rede. Diagnósticos por lote preservam
snapshots e deltas dos contadores; as últimas latências do SDK não viram percentis.

`complete` informa que todas as posições solicitadas foram processadas, não que passaram.
`passed` exige esse mesmo total de confirmações terminais com IDs comparados privadamente, mesma
conta TEST, intenção e agenda de 60 segundos verificadas no histórico anterior à
mistura com o cache de execução, sem erro
técnico ou interrupção. O código de saída é diferente de zero em falhas,
interrupção, resultado inconclusivo ou falha de encerramento. O preview pode
terminar com zero sem representar integração nativa. Uma amostra de 50 ordens
não estabelece uma garantia estatística de confiabilidade.
Uma rodada menor aprovada não certifica a carga de 50 operações.

Uma rodada em modo somente observação pode confirmar 50 ordens reconciliadas,
mas permanece `passed=false`: o journal não comprova que a execução original
ocorreu sem falhas de saída, interrupção ou encerramento.

Os testes em `tests/unit/test_m1_load_*.py` e
`tests/unit/test_native_m1_load_probe.py` são inteiramente sintéticos e offline,
incluindo HTTP/WebSocket falsos e journal cifrado real. A suíte padrão não executa
a rodada manual nem envia ordens à corretora.
