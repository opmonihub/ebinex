# Ferramentas de desenvolvimento

[Documentação](../docs/README.md) · [Contribuição](../CONTRIBUTING.md)

Ferramentas mantidas e testadas, separadas do runtime distribuído no wheel.
A suíte padrão é offline; diagnósticos nativos exigem opt-in e não devem rodar em CI.

| Ferramenta | Uso |
| --- | --- |
| [probe.py](probe.py) | Consultas e observação de sessão TEST |
| [homologate.py](homologate.py) | API pública TEST/OPTION (`M1`/`M5`/`M15`), máximo de duas tentativas |

Consulte `--help` de cada CLI para parâmetros e limites. Consultas usam
`--live-read-only`; execução TEST tem opt-ins próprios, journal e chave externa.

Leia [execução](../docs/order-execution.md) e
[armazenamento protegido](../docs/protected-storage.md) antes de diagnósticos
com ordens. Credenciais, sessões, journals, chaves e logs ficam fora do Git.
Scripts temporários de investigação são removidos ao encerrar o trabalho.
