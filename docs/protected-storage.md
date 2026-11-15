# Armazenamento protegido

[Índice](README.md) · [API](api-reference.md) · [Cobertura](protocol/coverage.md)

O módulo `ebinex_sdk.storage` oferece persistência local explícita. Ler um token
cifrado não autentica no broker: o consumidor ainda deve validar identidade,
conta TEST e validade no servidor antes de liberar prontidão. O módulo não faz
I/O de rede, não recebe senha e não carrega `.env`.

## Formato e chave

A dependência `cryptography` fornece AES-256-GCM. A resolução exata fica em
`uv.lock`. O provedor externo deve fornecer um arquivo binário com exatamente
32 bytes de chave aleatória, com permissões privadas, fora do diretório de dados.
O SDK não gera, deriva de senha, substitui nem salva essa chave. Não use os
valores sintéticos dos testes como chave de produção.

O formato binário v1 é `EBS1`, nonce aleatório de 12 bytes e ciphertext com tag GCM.
O caminho relativo e o identificador do formato entram como dados autenticados.
O JSON interno tem schema fechado e versão: identidade opaca, conta, ambiente
TEST, validade conhecida e payload permitido ficam autenticados e cifrados.
Não há pickle, dicionário `raw`, senha ou fallback em texto puro. A sessão admite
somente token e expiração; o journal admite somente `JournalEntry` tipado.

O campo aditivo opcional `order_snapshot` preserva a projeção tipada da última
ordem autoritativa, incluindo estado terminal e resultado monetário. Ele exige
`raw` vazio e correspondência de conta, intenção e IDs com a tentativa cifrada.
Assim, limpeza do cache ou restart não permitem regressão por eventos atrasados.
Registros antigos sem snapshot continuam legíveis; uma entrada TERMINAL legada
não é rebaixada por uma resposta não terminal e exige reconciliação conclusiva.
Erros de filesystem, permissões, lock, validação e criptografia são traduzidos
sem manter a exceção original em `__context__` ou `__cause__`; os diagnósticos
não retêm caminhos privados ou documentos decriptados nesses atributos.
Cada arquivo protegido tem limite de 4 MiB, incluindo envelope e tag; ultrapassar
esse limite gera erro, sem descartar entradas silenciosamente.

O arquivo `.store.ebs` autentica o armazenamento e registra os journals conhecidos.
Uma chave incorreta falha em `open()`. Cada vínculo identidade/conta/TEST tem um
snapshot de journal cifrado; o nome é um HMAC desse vínculo, sem identificadores
privados legíveis. A sessão fica em `auth/session.ebs`, com o vínculo cifrado
internamente para permitir descoberta sem senha. A ausência de um journal já
registrado, adulteração, schema inválido, versão desconhecida e arquivos não
registrados geram `StorageError` e exigem recuperação explícita.

## Permissões, lock e gravação

Em Linux, o proprietário deve ser o usuário atual, diretórios devem ter modo
0700 e arquivos 0600, inclusive a chave. Em Windows, o SDK inspeciona o proprietário
e cada regra da DACL real: somente o usuário atual e SYSTEM podem receber acesso.
ACL nula, regra de concessão desconhecida, acesso de outro principal ou proprietário
divergente falham. Novos objetos recebem DACL privada protegida; arquivos existentes
inseguros não são corrigidos silenciosamente. Administrators, Users e Everyone
não são concessões aceitas. A conta administradora do sistema continua podendo
assumir propriedade por privilégio do sistema operacional.

Links de dados/reparse points são rejeitados; a chave é resolvida novamente antes
do acesso, inclusive aliases por symlink. Uma chave resolvida dentro dos dados
ou com hard links é rejeitada. O diretório pai dos dados deve existir. Guarde os
dados em filesystem local com ACLs/locks e substituição atômica suportados; não
se pressupõe semântica equivalente em compartilhamentos de rede.

Um lock de processo não bloqueante, `flock` no Linux e `msvcrt.locking` no Windows,
mantém um único proprietário. Outro processo recebe `StorageBusyError`. O arquivo
`.owner.lock` permanece no disco e nunca deve ser removido para forçar aquisição;
o kernel libera a posse ao encerrar o processo. Não há lock distribuído.

A gravação usa arquivo temporário privado no mesmo diretório, `flush` e `fsync`,
depois substituição atômica. Linux também faz `fsync` do diretório após a
substituição; Windows usa `MoveFileExW` com `REPLACE_EXISTING | WRITE_THROUGH`.
Uma falha depois da substituição pode significar que a alteração já ocorreu;
o chamador deve reler o estado e não presumir que nada foi gravado. O sistema
operacional e o hardware precisam honrar suas garantias de flush; isso não
garante sobrevivência a falhas de hardware arbitrárias.

Um journal é registrado antes de sua primeira gravação. Crash nesse intervalo
deixa o armazenamento bloqueado por journal ausente, uma escolha conservadora.
Crash antes de substituir um snapshot existente preserva o anterior; temporários
cifrados não confirmados podem permanecer e são ignorados na restauração. Não
existe transação atômica entre vários arquivos. Métodos assíncronos serializam
operações e fazem I/O em worker; cancelamento espera a operação terminar. Ao
cancelar `open()`, a posse adquirida é liberada depois de o worker terminar.
Cancelamentos repetidos preservam essa espera e a exclusão de operações concorrentes.
Não compartilhe um objeto entre
event loops.

`StorageError` expõe `reason`, `native_code` e `native_code_domain` para
diagnóstico. O store classifica I/O, integridade, schema e permissões quando
possível; o código numérico pode ter domínio `win32` ou `errno`. Ausência de
código ou categoria não identifica causa. Logs devem permitir somente categorias
fixas e códigos numéricos, sem mensagens, caminhos ou contexto de exceções.
Esses dados não autorizam retry de ordens nem relaxamento de permissões.

## Uso explícito

Exemplo com caminhos fictícios; a chave já deve ter sido provisionada:

```python
from pathlib import Path

from ebinex_sdk.config import ProtectedStorageConfig
from ebinex_sdk.storage import ProtectedStore

store = ProtectedStore(
    ProtectedStorageConfig(
        data_directory=Path("/var/lib/ebinex-sdk/private-data"),
        key_file=Path("/run/secrets/ebinex-sdk/aes256.key"),
    )
)  # Construtor sem I/O.
await store.open()
try:
    stored = await store.read_stored_session()
    # Se houver sessão: confirmar identidade, TEST e validade no servidor.
finally:
    await store.close()  # Preserva os arquivos.
```

Windows pode usar, por exemplo, `C:\PrivateData\ebinex-sdk` e
`C:\SecureKeys\ebinex-sdk\aes256.storage-key`, ambos preparados com ACL privada.
`protect_private_path(path, directory=...)` é um utilitário explícito para preparar
objetos novos do usuário; o SDK não o aplica para reparar dados existentes.

`write_session(binding, session)`, `read_session(binding)` e
`read_stored_session()` não fazem validação de servidor. Expiração conhecida
gera erro na leitura. `invalidate_session(binding)` apaga só autenticação local,
inclusive expirada; preserva journal e não alega revogação remota.
`read_stored_session(allow_expired=True)` permite inspecionar o vínculo de um
registro expirado para invalidação explícita; não permite usar esse token para
autenticar. A leitura padrão continua rejeitando registros expirados.

`write_journal(binding, entry)`, `read_journal(binding, signal_id)` e
`list_journal(binding)` requerem vínculo explícito. Esses métodos persistem dados,
sem implementar deduplicação de ordens ou transições de domínio. `purge_journal`
é uma ação separada. Se houver INTENDED, DISPATCHING, UNKNOWN ou ACCEPTED,
exige `acknowledge_unresolved=True`; o expurgo grava snapshot vazio autenticado,
preservando o registro de existência do journal. Não execute expurgo para resolver
uma tentativa ambígua ou viabilizar retry: obtenha primeiro confirmação autoritativa
e preserve evidência externa da decisão.

## Backup e recuperação

1. Encerre o proprietário com `close()` e confirme que nenhum outro cliente abriu
   o armazenamento. Copie um snapshot completo de `.store.ebs`, `auth/` e `journal/`;
   preserve layout, integridade e permissões privadas. Não faça backup parcial de
   um journal nem copie enquanto um processo estiver gravando.
2. Faça backup da chave em um canal seguro separado dos dados, com controle de
   acesso e procedimento de recuperação testado. Nunca inclua chave e dados no
   mesmo arquivo de backup, repositório ou log. A chave é necessária para qualquer
   recuperação; perder a chave torna os registros irrecuperáveis.
3. Restaure chave e snapshot correspondentes em caminhos privados, mantendo a
   chave fora dos dados. Uma cópia cifrada com ACL pública deve ser preparada
   explicitamente pelo operador antes de abrir. Revalide a sessão no servidor e
   reconcilie tentativas antes de retomar envios.
4. Se chave, índice ou journal não puderem ser recuperados, interrompa envios e
   trate as tentativas como desconhecidas até investigação autoritativa. Não gere
   outra chave, apague arquivos nem escolha outro namespace para repetir sinais.

Criptografia autenticada não detecta restauração de um backup antigo íntegro nem
remoção completa de todos os dados. Não há contador externo antirrollback. O
operador precisa reconciliar estado do broker após restauração e manter política
de backup que evite reintroduzir sinais já enviados. Erros diagnosticados nunca
acionam criação automática de um namespace alternativo.

`.gitignore` cobre `.sessions/`, `.journals/`, `.storage-keys/`, `*.ebs`,
`*.storage-key` e logs. Os caminhos são configuráveis: acrescente padrões locais
antes de usar nomes diferentes. `.env.example` e `uv.lock` continuam versionáveis.
Ignore não substitui criptografia, ACL ou revisão do que será commitado.

Os testes usam somente identidades, tokens e chaves sintéticas. Cobrem adulteração,
chave incorreta, versão, expiração, vínculo, permissões reais, exclusão mútua entre
processos e crash antes da substituição; não provam autenticação nativa nem
reconciliação de ordens.
