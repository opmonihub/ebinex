# Contribuir

Leia [AGENTS.md](AGENTS.md), a [arquitetura](docs/architecture.md) e o
[índice da documentação](docs/README.md). Requer Python 3.11+ e `uv`.

## Validar na raiz

```powershell
uv sync --locked
uv run --locked python examples/inspect_scaffold.py
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked python -m build
uv run --locked python -m tools.validate_protocol_catalog
uv run --locked python -m tools.validate_protocol_catalog --check-schema
```

O exemplo e a suíte padrão são offline. Integrações são ignoradas sem
`--run-integration`; não habilite rede ou ordens em CI. Veja os opt-ins do
[teste nativo de leitura](tests/integration/README.md) e das
[ferramentas manuais](tools/README.md).

## Contratos

Preserve APIs assíncronas, modelos imutáveis, dinheiro com `Decimal` e datas
com fuso. Use quatro espaços, linhas de até 100 caracteres, Ruff e MyPy estrito.
Teste validações, estados e falhas relevantes à mudança.

I/O pertence aos transportes, enquadramento aos codecs e domínio aos serviços.
O núcleo não depende de navegador. TEST/OPTION/M1 é o recorte de execução;
funcionalidades sem contrato verificado falham explicitamente. Dados sintéticos
nunca são apresentados como tráfego nativo.

## Documentação e entrega

Mantenha guias curtos no [índice](docs/README.md); confira assinaturas/defaults
no código e atualize a [cobertura](docs/protocol/coverage.md) quando o suporte mudar.
Preserve fontes estruturadas usadas pelas fixtures. O histórico Git guarda
investigações anteriores; não duplique relatórios e planos na documentação de uso.
Confira links locais e inclusão dos documentos no sdist.

Requisitos ficam em [openspec/specs/](openspec/specs/), e changes concluídas em
[openspec/changes/archive/](openspec/changes/archive/). Valide artefatos alterados
com o CLI OpenSpec antes de arquivar.

Revise o diff antes de publicar. Não versione ambientes, caches, `dist/`, logs,
`.env`, sessões, journals ou chaves. Commits devem ser descritivos; PRs explicam
problema, mudança, validação e limitações, vinculando issues quando existirem.
