# SDK Ebinex Scaffold Implementation Plan

> **For agentic workers:** Execute inline using superpowers:executing-plans.

**Goal:** Criar aqui um scaffold instalável da biblioteca Python Ebinex.

**Architecture:** Cliente assíncrono com serviços de domínio, modelos tipados e
contratos separados para HTTP, WebSocket, SockJS e STOMP. Integrações ainda não
validadas falham explicitamente.

**Tech Stack:** Python 3.11+, HTTPX, websockets, Pydantic 2, hatchling, pytest, Ruff e mypy.

**Spec:** `docs/architecture.md`

## Global Constraints

- Trabalhar na pasta solicitada `C:/Users/Felipe/dev/app`.
- Criar o scaffold; não afirmar que a integração com a corretora já funciona.
- Não colocar credenciais reais em código, exemplos ou documentação.
- Não executar operações financeiras durante a validação do scaffold.

## Review Focus

- Credenciais ou tokens aparecendo em representações públicas.
- Valor de ordem zero, negativo ou não finito aceito pelo contrato.
- Candle sem fuso horário aceito como uma data de mercado inequívoca.
- Um recurso pendente retornando sucesso ou marcando o cliente como conectado.
- Pacote de distribuição faltando módulos ou o marcador `py.typed`.

## Task 1: Pacote e contratos do domínio

**Files:** `pyproject.toml`, `src/ebinex_sdk/config.py`,
`src/ebinex_sdk/models/`, `tests/unit/test_models.py`.

**Interfaces:** `ClientConfig`, `Credentials`, `Session`, `OrderRequest`, `Candle`.

- [x] Criar configuração de build, ferramentas e documentos do scaffold.
- [x] Escrever e executar testes de validação dos contratos antes da implementação.
- [x] Implementar configuração e modelos; confirmar os testes.

## Task 2: Cliente, serviços e transportes

**Files:** `src/ebinex_sdk/client.py`, `services/`, `transports/`, `protocols/`,
`tests/unit/test_client.py`.

**Interfaces:** `EbinexClient`, `FeatureNotImplementedError`, contratos de transporte.

- [x] Testar que recursos pendentes falham sem aparentar conexão ou execução.
- [x] Criar a fachada, serviços e pontos de implementação dos protocolos.
- [x] Confirmar que a suíte permanece offline e passa.

## Task 3: Exemplos e verificação

**Files:** `README.md`, `examples/`, `docs/roadmap.md`.

- [x] Executar o exemplo offline, testes, lint, formatação, tipos e build.
- [x] Inspecionar wheel/sdist e importar o pacote a partir do wheel.
- [x] Revisar o resultado e registrar o estado final.

## Execution record

- O usuário autorizou execução direta do scaffold; não aguardar nova rodada de design.
- Pasta inicialmente vazia, sem repositório Git; trabalhar diretamente nela, sem worktree ou commits.
- Testar apenas comportamento relevante dos contratos; não criar testes de arquivos ou getters triviais.
- Testes antes do código: 9 falhas esperadas por ausência do pacote; após implementar, 9 testes passaram.
- Verificação inicial de tipos: mypy sem erros em 24 arquivos de código.
- Ajustes de lint: mover leitura do `.env` para a inicialização síncrona do exemplo e usar `StrEnum`.
- `wait_result(id)` aceitará limites externos por `asyncio.timeout`; o scaffold não implementa espera.
- O `.env` criado pelo usuário foi preservado e carregado somente pelo exemplo explícito.
- Revisão independente: um problema de exposição de entradas em `ValidationError` foi reproduzido
  com dois testes novos falhando; `hide_input_in_errors=True` corrige a representação textual.
  Logs estruturados devem usar `errors(include_input=False)`, conforme documentado.
- A revisão não avaliou integração real, que está fora desta entrega; os pacotes são inspecionados
  separadamente na verificação final. Nenhum ajuste menor foi deixado pendente.
- Verificação final: 11 testes passaram; Ruff e formatação passaram; mypy sem erros
  em 24 arquivos. Executado em Python 3.14.7 no Windows.
- Build de wheel e sdist concluído. Inspeção: 28 entradas no wheel e 38 no sdist;
  módulos e `py.typed` presentes; nenhum `.env` ou bytecode incluído.
- Importação a partir do wheel, em diretório temporário e com isolamento de
  caminho, confirmou a versão `0.1.0.dev0` e o estado inicial desconectado.
