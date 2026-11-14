# Repository Guidelines

## Escopo e estrutura

O `ebinex-sdk` é uma biblioteca Python 3.11+ assíncrona, ainda em scaffold. Login,
consultas, streaming e ordens não estão implementados; métodos pendentes levantam
`FeatureNotImplementedError`. Nunca apresente respostas simuladas como integração real.

- `src/ebinex_sdk/`: cliente público, configuração, exceções e modelos.
- `services/`, `transports/` e `protocols/`, dentro do pacote: regras de domínio,
  I/O HTTP/WebSocket e enquadramento SockJS/STOMP, respectivamente.
- `tests/unit/`: contratos offline; `tests/integration/`: integrações futuras;
  `tests/fixtures/`: respostas sanitizadas.
- `examples/`: exemplos executáveis; `docs/`: arquitetura e roadmap; `openspec/`:
  configuração e artefatos de especificação.

Leia `docs/architecture.md` antes de alterar responsabilidades entre camadas.
O núcleo atual não depende de navegador, interface gráfica ou servidor HTTP.

## Desenvolvimento e validação

Execute na raiz, usando `uv` e a resolução de `uv.lock`:

```powershell
uv sync
uv run python examples/inspect_scaffold.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run python -m build
```

Esses comandos preparam `.venv`, demonstram o scaffold offline, executam testes,
verificam lint, formatação e tipos, e geram distribuições em `dist/`.
Não versione ambientes, caches ou distribuições geradas.

## Estilo e contratos

Use quatro espaços, linhas de até 100 caracteres, `snake_case` para funções e
módulos e `PascalCase` para classes. Mantenha anotações compatíveis com MyPy estrito.
Use Ruff para imports e formatação. Preserve APIs assíncronas, modelos Pydantic
imutáveis, `Decimal` para dinheiro e datas com fuso horário.

## Testes

Use pytest e pytest-asyncio, com arquivos `test_*.py` e funções `test_*`.
Cubra validações, estados e falhas de cada mudança. Não há percentual mínimo
de cobertura configurado. A suíte padrão deve permanecer offline; testes reais
exigem ativação explícita e marcador `integration`. Nunca envie ordens reais
durante verificações automáticas.

## Segurança e configuração

Não leia nem exponha `.env`, senhas, cookies, tokens ou dados pessoais em logs,
fixtures ou commits. Use `SecretStr` e exemplos fictícios em `.env.example`.
O SDK não carrega `.env` automaticamente nem persiste sessões atualmente.
Autenticação automática e sessões protegidas exigem implementação e validação;
não contorne CAPTCHA ou 2FA. Não repita automaticamente ordens de resultado ambíguo.

## Commits e pull requests

Esta pasta ainda não possui histórico Git. Ao versionar, use mensagens descritivas,
como `docs: documentar configuração`. PRs devem explicar objetivo, mudanças,
validação executada, limitações e alterações de contrato; vincule issues quando
existirem. Atualize exemplos e documentação afetados.
