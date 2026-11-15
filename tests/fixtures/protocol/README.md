# Projeções documentais do protocolo

Estes JSONs preservam fontes, cenários, data com fuso, precisão, transformações
e projeções sanitizadas da investigação. `documentary_only=true` significa que
não são frames brutos ou respostas completas para testes de parser.

Cada fonte distingue tráfego nativo, navegador, código público e inferência.
TEST não comprova REAL; operações no navegador não homologam execução Python.
Os limites atuais estão na [cobertura](../../../docs/protocol/coverage.md).

Aliases têm escopo por coleta e preservam relações sem revelar IDs originais.
Dados não retidos permanecem desconhecidos; exemplos inventados têm classificação
sintética. Não inclua credenciais, tokens, cookies, provas, dados pessoais,
extratos ou payloads privados. Uma data com precisão de dia não representa
um instante exato observado.

O [manifesto](../../../docs/protocol/catalog.json) referencia as fontes e suas
fixtures. Relatórios JSON de origem necessários à proveniência foram preservados
em `docs/protocol/`. As [fixtures de parser](../parsers/README.md) são sintéticas
e separadas destas projeções.

Para conferir estrutura, referências e schema na raiz:

```powershell
uv run --locked python -m tools.validate_protocol_catalog
uv run --locked python -m tools.validate_protocol_catalog --check-schema
```

A validação é offline: não reproduz tráfego, autentica nem envia ordens.
O [catálogo técnico](../../../docs/protocol/README.md) explica classificação de
prontidão e atualização de fontes. Novas coletas exigem ativação explícita;
nenhuma ação demo é autorizada por uma fixture.
