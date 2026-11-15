# Configuração

[Índice](README.md) · [Guia inicial](getting-started.md) · [Execução](order-execution.md)

`ClientConfig`, `Credentials`, `AuthPersistenceConfig`, `OrderJournalConfig` e
`ProtectedStorageConfig` são modelos Pydantic imutáveis, com campos extras
recusados. Construí-los não faz I/O. O SDK não lê `.env` ou variáveis de ambiente
para preencher a configuração.

## Credenciais e ambiente

Passe `Credentials(email=..., password=SecretStr(...))` ao cliente ou à
autenticação explícita. `code_2fa` e `captcha_code` são campos secretos opcionais;
não implementam aquisição ou resolução automática de desafios.
`InterventionRequiredError` sinaliza necessidade de intervenção.

`AccountEnvironment.TEST` é o ambiente padrão. A listagem e a superfície podem
mostrar a existência de contas REAL; sua seleção e execução são recusadas pelo
runtime. Aliases da superfície não substituem IDs de `accounts.list()`.

`.env.example` documenta nomes ilustrativos. O exemplo `read_market.py` e o teste
de integração leem variáveis explícitas do processo após seus opt-ins; isso não
altera o contrato da biblioteca. Não inclua credenciais em argumentos, código,
relatórios ou commits.

## Defaults do cliente

Tempos são segundos. Valores temporais exigem números positivos e finitos.

| Campo | Padrão | Finalidade |
| --- | --- | --- |
| `http_base_url` | `https://api.ebinex.com` | Origem HTTP |
| `sockjs_base_url` | `https://ws.ebinex.com/ws` | Base SockJS |
| `environment` | `TEST` | Ambiente permitido da sessão |
| `enable_test_orders` | `False` | Opt-in booleano estrito de execução TEST |
| `request_timeout` | `30.0` | Orçamento de I/O do transporte |
| `connection_timeout` | `30.0` | Abertura e sincronização inicial |
| `asset_cache_ttl` | `30.0` | Validade monotônica do inventário |
| `balance_cache_ttl` | `5.0` | Parâmetro de configuração; não promete cache de saldo no preflight |
| `clock_sample_ttl` | `10.0` | Idade máxima da amostra de relógio |
| `clock_uncertainty_budget` | `0.5` | Incerteza admissível do relógio |
| `transport_budget` | `1.0` | Margem temporal reservada antes do alvo |
| `entry_cutoff` | `5.0` | Fechamento local antes da entrada; mínimo de cinco segundos |
| `max_pending_signals` | `32` | Capacidade de tentativas concorrentes aguardando execução |
| `event_queue_size` | `256` | Capacidade das filas de eventos |
| `auth_retry_limit` | `3` | Campo validado e reservado; o runtime atual não o usa para repetir login |
| `retry_initial_delay` | `0.25` | Atraso inicial de recuperação realtime |
| `retry_max_delay` | `30.0` | Teto do backoff de recuperação |
| `retry_jitter` | `0.25` | Fração de jitter, no intervalo `(0, 1]` |

Os inteiros de capacidade são estritos e positivos. `retry_initial_delay` não
pode exceder `retry_max_delay`. Recuperação de transporte não significa retry
de uma ordem; sinais ambíguos nunca são publicados novamente automaticamente.
Consulte [execução e deadline](order-execution.md) e [arquitetura](architecture.md).

## Persistência de sessão e journal

Por padrão, `auth_persistence.enabled=False` e `order_journal.storage=None`.
Consultas podem funcionar sem arquivos protegidos. Ordens exigem journal
disponível, durável e com posse exclusiva.

Este trecho configura caminhos fictícios para execução TEST; não conecta nem
provisiona a chave. A chave externa de 32 bytes e as permissões privadas precisam
estar preparadas conforme [armazenamento protegido](protected-storage.md).

```python
from pathlib import Path

from ebinex_sdk import (
    AuthPersistenceConfig,
    ClientConfig,
    OrderJournalConfig,
    ProtectedStorageConfig,
)

storage = ProtectedStorageConfig(
    data_directory=Path("C:/PrivateData/ebinex"),
    key_file=Path("C:/SecureKeys/ebinex.storage-key"),
)
config = ClientConfig(
    enable_test_orders=True,
    auth_persistence=AuthPersistenceConfig(enabled=True, storage=storage),
    order_journal=OrderJournalConfig(storage=storage),
)
```

As configurações iguais compartilham um proprietário, mantendo namespaces
distintos para sessão e journal. A chave deve ficar fora do diretório de dados.
A validação de configuração é lexical; o store confere caminhos resolvidos,
integridade, permissões e lock ao abrir. Arquivos inseguros ou adulterados falham
sem fallback em texto puro ou namespace alternativo.

Restauração valida identidade e conta TEST no servidor antes de publicar a sessão.
Invalidar autenticação ou desconectar preserva tentativas. Consulte
[backup e recuperação](protected-storage.md#backup-e-recuperação).

## Sessão persistida

`auth.restore()` retorna `None` sem registro. Quando há sessão cifrada, valida
identidade em `/users` e a mesma conta TEST em `/users/listAccounts` antes de
publicá-la no contexto. Expiração, revogação ou divergência retiram autenticação
e prontidão, preservando tentativas. Chave incorreta, corrupção ou erro de
armazenamento não provocam fallback para novo login.

`auth.authenticate(credentials=None)` tenta restaurar primeiro. Credenciais
explícitas permitem um login quando não há sessão utilizável; sem credenciais,
falha. Não há renovação natural ou loop de login implementado.
`auth.invalidate_local()` remove autenticação local/persistida, sem revogação
remota nem exclusão do journal. `auth.logout()` permanece não implementado.

`disconnect()` libera recursos e preserva dados em disco. Para reabrir a sessão,
crie outra instância. Restaurar autenticação não significa STOMP conectado ou
ordens prontas; `connect()` continua a sincronização e reconciliação sem replay.

## Dependências injetadas

`EbinexClient` aceita `http`, `websocket`, `websocket_factory`, `clock`,
`auth_store` e `journal` explicitamente. `websocket` e `websocket_factory` são
mutuamente exclusivos; uma factory fornece um transporte novo por reconexão.
Stores externos devem honrar os contratos de proteção e propriedade.
Esses pontos permitem testes sintéticos offline; não constituem evidência nativa.
