# Restauração de sessão TEST

`auth.restore()` tenta ler a sessão configurada e devolve `None` quando não há
registro. Um token restaurado só entra no contexto após confirmação pelo servidor:
`GET /users` recebe Authorization e o accountId TEST protegido; somente `id` é
projetado e comparado à identidade cifrada. `GET /users/listAccounts` deve confirmar
a mesma conta regular TEST. Outros campos do perfil não são preservados.

O shape de identidade top-level `id` foi validado no probe nativo documentado em
`docs/protocol/native-read-only-report.json`; os testes de restauração usam HTTP
sintético e arquivos realmente cifrados. Separadamente, a
[observação nativa de consultas](protocol/native-sdk-session-60min-report.json)
registrou 3600,030 segundos e 719 amostras READY, sem indisponibilidade amostrada,
lacuna de amostragem ou troca de geração. A restauração posterior sem credenciais
criou nova instância no mesmo processo, confirmou a mesma conta TEST e levou
997 ms. Isso não representa restart entre processos, renovação natural de token
ou validação de ordens; a amostra enviou zero ordens e `orders_ready` permaneceu
falso. Renovação natural não foi observada.

Expiração conhecida, revogação 401/403 ou divergência de identidade/conta removem
a autenticação local persistida, invalidam geração/prontidão e levantam
`AuthenticationError`. O journal é preservado. Erros de transporte, chave, schema,
adulteração ou armazenamento não geram login nem criação de namespace alternativo.
A sessão permanece fora do contexto se a validação não puder terminar.

`auth.authenticate(credentials=None)` tenta restaurar primeiro. Se não houver
sessão, ou se houver uma falha de autenticação, credenciais fornecidas explicitamente
permitem uma única chamada a `login`. Sem credenciais, a operação falha. Não existe
loop automático de login/renovação. `auth.login(credentials)` continua sendo a ação
explícita de novo login e persiste somente depois de confirmar identidade e TEST.

Configuração fictícia, supondo chave externa já provisionada com as permissões
descritas em [protected-storage.md](protected-storage.md):

```python
from pathlib import Path

from ebinex_sdk import ClientConfig, EbinexClient
from ebinex_sdk.config import AuthPersistenceConfig, ProtectedStorageConfig

config = ClientConfig(
    auth_persistence=AuthPersistenceConfig(
        enabled=True,
        storage=ProtectedStorageConfig(
            data_directory=Path("/var/lib/ebinex-sdk/private-data"),
            key_file=Path("/run/secrets/ebinex-sdk/aes256.key"),
        ),
    )
)
client = EbinexClient(config=config)  # Não abre arquivos, sockets nem pools.
try:
    await client.auth.authenticate()  # Restaura e valida; sem senha automática.
    balance = await client.accounts.balance()
finally:
    await client.disconnect()
```

`auth_persistence.enabled=False` é o padrão. Consultas autenticadas não exigem
persistência. A configuração separada `order_journal.storage` pode usar o mesmo
`ProtectedStorageConfig`; o contexto compartilha uma posse exclusiva quando os
objetos de configuração são iguais. Não configure aliases diferentes para o mesmo
diretório. Configuração de arquivo e store injetado para a mesma função entram em
conflito e falham; não há fallback implícito. O protocolo legado injetável
`SessionStore.load/save/invalidate` continua aceito sem configuração de arquivo:
como não contém vínculo, exige descobrir uma única conta TEST e confirmar o perfil
no servidor. Cabe ao implementador externo garantir proteção equivalente dos dados.

`auth.invalidate_local()` invalida memória, geração e autenticação persistida, sem
apagar tentativas nem alegar revogação no servidor. A operação é bloqueada durante
tentativa ativa. `auth.logout()` permanece explicitamente pendente porque não há
contrato verificado de logout remoto. Trocar a conta TEST confirmada atualiza o
vínculo persistido; a prontidão precisa ser reconstruída.

`disconnect()` interrompe refresh de mercado, fecha transportes e libera os stores
que o contexto abriu. Preserva sessão e journal no disco. Cancelamento espera a
limpeza terminar, inclusive se repetido; startup parcial também libera recursos.
Clientes fechados não são reabertos: construa outro cliente para nova sessão.
Stores injetados não têm ciclo de vida assumido pelo contexto.

Restauração bem-sucedida deixa o contexto em SYNCING. Não significa STOMP conectado,
canal inscrito, relógio confiável, reconciliação concluída ou ordens prontas.
`connect()` continua com inventário e sincronização realtime para consultas.
`is_connected` indica STOMP; `readiness.orders_ready` também exige autorização e
os demais requisitos de execução. A autorização atual de TEST usa
`ClientConfig(enable_test_orders=True)`, sessão válida, conta TEST e journal
protegido, além de heartbeat, relógio, inscrições, handshake, reconciliação e
estado READY. O opt-in é falso por padrão. `authorization_ready` não ativa
`proof_available` e o contrato omite `interactionProof`, conforme o
[teste nativo de baixo nível](protocol/native-sdk-demo-order-report.json).
Esse relatório confirmou uma ordem sem usar `orders.place()`; a homologação
nativa da API pública ainda está pendente. REAL não é suportado.

Restaurar autenticação não repete ordens do journal. Tentativas DISPATCHING ou
UNKNOWN são reconciliadas por identidade exata; falta de confirmação continua
ambígua e não autoriza retry. Invalidar autenticação ou fechar o cliente preserva
esses registros. O [baseline Linux](linux-validation.md) validou permissões,
lock e roundtrip sintético entre processos em WSL2; a suíte integrada final
também passou, com 791 testes offline. Isso não é restauração autenticada no
broker Linux ou homologação de ordens nativas por Linux.
Sempre chame `disconnect()` ao terminar, inclusive após autenticação explícita.
