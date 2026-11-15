# Ferramentas de desenvolvimento

[Documentação](../docs/README.md) · [Contribuição](../CONTRIBUTING.md)

Ferramentas mantidas e testadas, separadas do runtime distribuído no wheel.
A suíte padrão é offline; diagnósticos nativos exigem opt-in e não devem rodar em CI.

| Ferramenta | Uso |
| --- | --- |
| [validate_protocol_catalog.py](validate_protocol_catalog.py) | Catálogo, schema e referências offline |
| [native_query_probe.py](native_query_probe.py) | Consultas e observação de sessão TEST |
| [native_m1_stream_probe.py](native_m1_stream_probe.py) | Stream M1, somente leitura |
| [native_operation_surface_probe.py](native_operation_surface_probe.py) | Contagens e configurações por ativo/modalidade |
| [native_process_restart_probe.py](native_process_restart_probe.py) | Restauração protegida em outro processo |
| [native_order_homologation.py](native_order_homologation.py) | API pública TEST/M1, máximo de duas tentativas |
| [native_demo_order_probe.py](native_demo_order_probe.py) | Transporte de baixo nível, uma tentativa TEST; BTCUSDX/M1 ou CRXUSDT/M5/M15 |
| [native_m1_load_probe.py](native_m1_load_probe.py) | Carga TEST/M1 com preview offline; [roteiro](../docs/m1-load-test.md) |

Consulte `--help` de cada CLI para parâmetros e limites. O probe de baixo nível
não homologa M5/M15 para publicação pela API pública. Consultas usam
`--live-read-only`; execução TEST tem opt-ins próprios, journal e chave externa.

```powershell
uv run --locked python -m tools.validate_protocol_catalog
uv run --locked python -m tools.validate_protocol_catalog --check-schema
```

Leia [execução](../docs/order-execution.md) e
[armazenamento protegido](../docs/protected-storage.md) antes de diagnósticos
com ordens. Credenciais, sessões, journals, chaves e logs ficam fora do Git.
Scripts temporários de investigação são removidos ao encerrar o trabalho.
