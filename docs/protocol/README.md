# Catálogo técnico do protocolo

[Índice](../README.md) · [Cobertura](coverage.md) · [Fixtures](../../tests/fixtures/README.md)

O [manifesto](catalog.json) descreve contratos HTTP/SockJS/STOMP, fontes,
escopos e lacunas. O [schema](catalog.schema.json) é gerado dos modelos em
`tools/protocol_catalog_models.py`. Catálogo, relatórios de origem e fixtures
são documentação estruturada; não integram o runtime do wheel.

## Interpretar os dados

Cada afirmação distingue tráfego observado, interface, código público,
inferência, exemplo sintético e informação desconhecida. Ambiente, modalidade,
data/precisão e método de coleta delimitam a evidência. TEST/OPTION não estabelece
suporte REAL ou de retrações. Projeções sanitizadas não são frames brutos de parser;
as [fixtures sintéticas](../../tests/fixtures/parsers/README.md) são separadas.

O runtime atual está na [cobertura](coverage.md). Parte dos campos históricos do
manifesto permanece conservadora: `stomp-execute-send`, por exemplo, tem
`ready_for_integration=false` e `python_validation=unverified`, embora a API
pública TEST/M1 tenha evidência posterior. Esses metadados não habilitam ou
bloqueiam o código automaticamente; sua promoção exige revisão de fontes,
escopos e perguntas abertas.

Os JSONs remanescentes preservam fontes referenciadas pelas fixtures e a
homologação TEST limitada. Relatórios narrativos, previews e planos antigos
podem ser recuperados no histórico Git.

## Validação offline

Na raiz, após `uv sync --locked`:

```powershell
uv run --locked python -m tools.validate_protocol_catalog
uv run --locked python -m tools.validate_protocol_catalog --check-schema
```

O primeiro comando verifica estrutura, referências, proveniência, sanitização,
cobertura AST e consistência da prontidão. O segundo compara o schema salvo
com o gerado. Ambos permanecem offline e não consultam credenciais nem enviam ordens.

Após alterar os modelos, regenere o schema e confira o resultado:

```powershell
uv run --locked python -m tools.validate_protocol_catalog --write-schema
uv run --locked python -m tools.validate_protocol_catalog --check-schema
```

Exigir prontidão documental é uma verificação distinta:

```powershell
uv run --locked python -m tools.validate_protocol_catalog --require-ready stomp-execute-send
```

Nesse snapshot, a saída é `require_ready[0]: not-ready`, código 1 esperado.
Isso reflete o campo conservador do manifesto; não executa nem diagnostica uma
ordem do runtime. Validação estrutural bem-sucedida também não prova integração real.

## Atualizar fontes

Registre origem, data com fuso, escopo, transformações e limites da observação.
Sanitize antes de persistir; exclua credenciais, tokens, cookies, IDs privados,
provas, dados pessoais e payloads completos. Não reconstrua campos ausentes.
Novas coletas nativas e operações TEST precisam de opt-in explícito e limites;
use as [ferramentas mantidas](../../tools/README.md). A suíte padrão é offline.
