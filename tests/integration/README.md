# Integração

O teste [test_native_read_only.py](test_native_read_only.py) verifica login,
conta TEST, saldo e inventário por HTTP nativo. Não envia ordens. A suíte padrão
o ignora e impede rede externa nos demais testes.

Para uma execução manual autorizada, forneça `EBINEX_EMAIL` e `EBINEX_PASSWORD`
explicitamente no ambiente do processo. `EBINEX_ENVIRONMENT` deve ser TEST, seu
padrão. Nenhum `.env` é carregado automaticamente.

```powershell
uv run --locked pytest tests/integration -m integration --run-integration
```

Sem `--run-integration`, o teste é ignorado. Com a flag e sem credenciais,
também é ignorado; não ocorre fallback para outra conta. Não habilite esse
opt-in em checks automáticos. Diagnósticos de stream, restauração e ordens
têm [ferramentas próprias](../../tools/README.md) e não integram este teste.

Os testes unitários usam transportes e dados sintéticos. Resultados reais
precisam de evidência própria, com os limites descritos no
[escopo de cobertura](../../docs/protocol/coverage.md).
