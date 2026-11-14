# Tasks

Esta lista registra a aplicação do catálogo. As capturas descritas no
design já foram feitas; sua conclusão não autoriza repetir mutações na suíte
automática nem implementar os serviços do SDK. Perguntas abertas podem resultar
em lacunas documentadas; não exigem inventar um contrato para concluir o catálogo.

## 1. Estrutura e contrato do catálogo

- [x] 1.1 Criar os modelos do manifesto fora de `src/ebinex_sdk/`, com IDs, escopos, fontes por afirmação, datas com fuso, status e perguntas abertas; verificar exemplos válidos e rejeição de campos/estados inválidos por testes offline.
- [x] 1.2 Gerar `docs/protocol/catalog.schema.json` a partir dos mesmos modelos e documentar a estrutura em `docs/protocol/README.md`; verificar que regenerar o schema não produz diferença e que os exemplos documentados são válidos.
- [x] 1.3 Definir identidade normalizada de contratos HTTP e STOMP, incluindo direção e escopo; verificar com casos de duplicidade, variantes legítimas e destinos com `\c` nos headers.

## 2. HTTP, ativos e cobertura da API pública

- [x] 2.1 Preencher `catalog.json` com os contratos HTTP do design e sua proveniência individual, preservando lacunas de logout, consulta individual e autenticação nativa; verificar que cada linha do inventário inicial tem um ID ou classificação explícita.
- [x] 2.2 Registrar o contrato de `availableSymbols`, campos de `configModes` e regra OPEN + ACTIVE, preservando símbolos e modos ausentes; verificar com casos documentais de BTCUSDT aberto/inativo, BTCUSDX ativo e modalidade sem configuração.
- [x] 2.3 Registrar a consulta de candles BTCUSDX/M5 e o histórico filtrado por conta, incluindo unidades, parâmetros, formatos divergentes e paginação ainda parcial; verificar referências às observações e ausência de conclusões não sustentadas sobre bordas temporais.
- [x] 2.4 Classificar as famílias adjacentes, caminhos REST alternativos de ordens e rotas de navegação; verificar que depósitos, saques, OAuth, cadastro, gamificação e spot não ampliam a cobertura operacional declarada do SDK.
- [x] 2.5 Criar `coverage.md` relacionando todos os métodos públicos atuais e o ciclo de vida aos IDs ou lacunas, por ambiente/modalidade; verificar a matriz contra `client.py` e os quatro serviços, sem editar suas implementações.

## 3. Realtime e regras observadas

- [x] 3.1 Catalogar as sete famílias de destinos do design, comandos, direções, escopos e envelopes distintos; verificar exemplos de SUBSCRIBE, UNSUBSCRIBE, SEND e MESSAGE sem tratar book como confirmação de execução.
- [x] 3.2 Documentar a troca IDXUSDT → BTCUSDX e M1 → M5 → M1, as inscrições de conta e o header de geração; verificar a sequência observada e deixar rejeição de eventos atrasados como pendência onde não foi exercitada.
- [x] 3.3 Registrar as três ordens demo observadas, com aliases por coleta, `invest` string/número, datas por canal, BULL/BEAR, prova redigida e PENDING → OPEN → WIN/LOSE; verificar correlação entre envio e eventos, preservando o método de identificação das linhas de histórico em cada coleta.
- [x] 3.4 Registrar a reconexão limpa após liquidação, CONNECT/CONNECTED, restauração TEST, probe vazio de order-ready e retorno a HEALTHY; verificar que não se afirma cobertura de resume-ready, heartbeat negociado ou falha durante envio sem evidência correspondente.
- [x] 3.5 Documentar as diferenças entre os dois clientes encontrados no bundle e a diferença entre socket, canal e gráfico prontos; verificar a presença do diagnóstico do iframe vazio e da comparação com o Chrome funcional.
- [x] 3.6 Catalogar o filtro de inteiros da UI, as tentativas decimais recusadas, o bloqueio OPTION de 5 segundos e o agendamento por vela; verificar offline a proveniência, a separação entre relógio/contador e horários de chegada, os dois envios IDXUSDT em instantes diferentes e as lacunas de validação pelo servidor, sem iniciar novas ordens ou alterar o contrato Decimal do SDK.

## 4. Evidências sanitizadas e procedimento de coleta

- [x] 4.1 Promover as projeções já disponíveis para evidências documentais em `tests/fixtures/protocol/`, com cenário, fonte, timestamp e transformações; verificar referências e rótulos que impedem confundi-las com frames brutos ou exemplos sintéticos.
- [x] 4.2 Documentar em `capture-workflow.md` o uso de ferramentas estruturadas, seleção TEST, instrumentação temporária, escopo de ação e remoção do observador; verificar que a reprodução não exige leitura/exportação de cookies, tokens ou credenciais e não inicia ordens automaticamente.
- [x] 4.3 Completar, somente por coleta de leitura autorizada quando disponível, os metadados de negociação SockJS e valores permitidos de `heart-beat`; verificar a retenção apenas de caminhos parametrizados, nomes de parâmetros e valores não sensíveis, ou registrar a lacuna com critério de resolução.
- [x] 4.4 Registrar as pendências específicas de interactionProof suportado, limites/paginação, expiração/desafios e reconciliação ambígua; verificar que cada uma aponta os contratos afetados e bloqueia somente a prontidão correspondente, sem propor bypass ou repetição de ordens.
- [x] 4.5 Revisar sanitização das evidências e seus aliases, incluindo URLs, emails, IPs, IDs, nonces e provas; verificar casos de rejeição com dados fictícios e confirmar que o relatório nunca imprime o valor sensível detectado.

## 5. Verificador offline e critérios de prontidão

- [x] 5.1 Criar `tools/validate_protocol_catalog.py` para validar modelo, IDs, referências e confinamento dos caminhos de fixture; verificar casos de arquivo ausente, referência desconhecida, duplicidade e tentativa de escape de diretório em `tests/unit/test_protocol_catalog.py`.
- [x] 5.2 Validar proveniência, cobertura e consistência de prontidão, com `--require-ready <contract-id>`; verificar que um catálogo incompleto honesto passa estruturalmente, mas um contrato bloqueado falha na checagem de prontidão.
- [x] 5.3 Cobrir afirmação estática indevidamente promovida a observada, exemplo sintético usado como prova, conflito entre versões e modo ausente marcado elegível; verificar saídas não zero e mensagens com apenas ID/caminho de campo seguro.
- [x] 5.4 Documentar os comandos do verificador e suas saídas no README do catálogo; executá-los sem acesso à rede e verificar que o processo não abre navegador nem exige credenciais.

## 6. Integração documental e validação final

- [x] 6.1 Atualizar `README.md`, `docs/architecture.md`, `docs/roadmap.md` e `tests/fixtures/README.md` com links e distinção entre contrato investigado e integração implementada; verificar links e preservar as declarações de scaffold.
- [x] 6.2 Executar o verificador sobre o catálogo entregue e a comparação de cobertura completa; verificar ausência de referências quebradas, segredos e afirmações de prontidão incompatíveis com as lacunas.
- [x] 6.3 Executar na raiz `uv sync`, `uv run python examples/inspect_scaffold.py`, `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` e `uv run python -m build`; verificar saídas de sucesso e garantir que caches, ambientes e distribuições não entram na entrega.
- [x] 6.4 Executar `openspec validate catalog-ebinex-protocol --strict` e revisar o inventário contra a spec; verificar que testes padrão seguem offline e que nenhum item apresenta o SDK como operacional.

## Workflow follow-up

- Catálogo implementado e verificado; revisar a entrega antes de arquivar a mudança.
- Implementação de login, transportes, streams e ordens do SDK requer mudanças próprias, apoiadas nos contratos cujo critério de prontidão tenha sido atendido.
- Arquivar esta mudança somente após implementar e verificar a entrega do catálogo; a criação destes artefatos não conclui as tarefas acima.
