# Ferramentas de desenvolvimento

Esta pasta contém ferramentas mantidas e cobertas pelos testes do projeto.
O wheel distribui somente `ebinex_sdk`; estas ferramentas não integram seu runtime.
Scripts avulsos usados durante uma investigação são removidos ao encerrá-la.

| Ferramentas | Uso |
| --- | --- |
| `validate_protocol_catalog.py`, `protocol_catalog_models.py`, `protocol_sanitization.py` | Validar catálogo, schema e projeções sanitizadas offline |
| `native_query_probe.py`, `native_m1_stream_probe.py`, `native_operation_surface_probe.py`, `native_process_restart_probe.py` | Diagnósticos de leitura/restauração com ativação explícita |
| `native_order_homologation.py`, `native_demo_order_probe.py` | Homologação manual de ordens TEST com limites e journal |
| `native_m1_load_probe.py` | Carga manual TEST/M1, com preview offline e limite de 50 tentativas |
| `_native_observation.py`, `_m1_execution_events.py`, `_m1_load_log.py` | Apoio aos diagnósticos, projeções sanitizadas e gravação durável |

Validação offline do catálogo:

```powershell
uv run python tools/validate_protocol_catalog.py --check-schema
```

Os testes padrão usam tráfego sintético e não executam ordens nativas. Diagnósticos
com rede exigem os opt-ins documentados e nunca devem ser disparados automaticamente
por CI. Credenciais, sessões, chaves e journals ficam fora do Git.

Consulte o [roteiro de carga](../docs/m1-load-test.md), o
[diagnóstico técnico](../docs/m1-reliability-debug-2026-11-14.md) e as regras de
[armazenamento protegido](../docs/protected-storage.md) antes dos testes manuais.
