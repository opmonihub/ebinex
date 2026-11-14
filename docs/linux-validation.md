# Validação Linux local

Em 2026-11-14, o snapshot integrado do SDK passou em Linux local real:
**791 testes passaram, cinco foram ignorados**, em 61,28 segundos. Ruff,
formatação, MyPy e build também passaram. Os testes são offline e sintéticos;
não houve login na corretora, envio de ordens ou deploy VPS nesta frente.
O [relatório sanitizado](protocol/linux-validation-report.json) contém comandos,
resultados, hashes por arquivo e limites da evidência.

## Ambiente isolado e origem

A Ubuntu registrada originalmente não iniciava porque seu VHD não estava no
caminho esperado. Ela não foi reparada, removida ou alterada. Foi criada uma
distribuição WSL2 separada, `EbinexSdkValidation20261114`, em diretório temporário
exclusivo. A distribuição original continua sendo a padrão. Nenhum recurso
Windows, boot, BIOS ou configuração global do WSL foi modificado.

| Item | Evidência |
| --- | --- |
| Host | Windows com WSL 2.6.3.0 já instalado. |
| Guest | Ubuntu 24.04.4 LTS, x86_64; kernel `6.6.87.2-microsoft-standard-WSL2`. |
| Testes | Usuário Linux sem privilégios, UID/GID 1000, sem executar como root. |
| Filesystem | ext4 do VHD da nova distribuição, confirmado por `findmnt`. |
| Python e uv | CPython 3.12.3; uv 0.11.23 GNU/Linux. |
| Dependências | `uv sync --locked --offline --python /usr/bin/python3`, exit 0. |
| Fontes | Cópia permitida para ext4; sem `.env`, `.git`, credenciais, logs ou dados privados. |

A importação seguiu o
[procedimento oficial Microsoft](https://learn.microsoft.com/en-us/windows/wsl/use-custom-distro),
com nome e destino novos e `--version 2`, exit 0. Não foi usada a opção insegura
de VHD esparso sugerida pela mensagem informativa do WSL.

A [imagem oficial Ubuntu](https://releases.ubuntu.com/noble/ubuntu-24.04.4-wsl-amd64.wsl)
tem 391.541.571 bytes e SHA256
`9b2f7730dc68227dd04a9f3e5eab86ad85caf556b8606ad94f1f29ff5c4fd3f5`.
O hash foi conferido contra
[SHA256SUMS](https://releases.ubuntu.com/noble/SHA256SUMS), cuja
[assinatura](https://releases.ubuntu.com/noble/SHA256SUMS.gpg) foi verificada
em chaveiro GPG temporário. A impressão digital
`843938DF228D22F7B3742BC0D94AA3F0EFE21092` corresponde ao
[guia oficial de verificação](https://ubuntu.com/tutorials/how-to-verify-ubuntu).
O uv veio da [release oficial 0.11.23](https://github.com/astral-sh/uv/releases/tag/0.11.23),
com checksum conferido. Nenhum instalador remoto de shell foi executado.

## Snapshot e verificações finais

O snapshot final contém 186 arquivos permitidos, copiados para
`/home/sdkcheck/ebinex-validation/final`, dentro do ext4. O tar de 2.447.360 bytes
tem SHA256 `82fd07e3e06ce9c49b9b56cfe048b400725e5a21bd295ae2e629331d8b9c78ba`.
O `uv.lock` preservado tem SHA256
`8a42f3dccddd8bba033ff1fad995af8771dec2cd55559f3c101a506186ab3894`.
Hashes de runtime, testes e ferramentas estão no relatório. O runtime e os
testes permaneceram iguais na conferência final. O helper
`tools/native_order_homologation.py` recebeu alteração posterior; essa revisão
mais nova não é coberta pelo resultado do snapshot Linux aqui identificado.

Os comandos foram executados no guest, como UID 1000, com
`UV_NO_ENV_FILE=1` e cache uv exclusivo:

| Comando após `uv run --offline --no-sync` | Resultado |
| --- | --- |
| `pytest -q -p no:cacheprovider --tb=short` | 791 passed, 5 skipped, 61,28s; exit 0. |
| `ruff check .` | All checks passed; exit 0. |
| `ruff format --check .` | 133 arquivos formatados; exit 0. |
| `mypy` | Nenhum problema em 48 arquivos; exit 0. |
| `python -m build --installer uv` | sdist e wheel gerados; exit 0. |

Quatro skips são regressões de junction específicas de Windows e um é a
integração nativa, que não foi habilitada. O build usa isolamento padrão com
Hatchling 1.33.0. Uma tentativa anterior sem isolamento não encontrou Hatchling
no venv de desenvolvimento; a execução isolada resolveu esse requisito de build.
Uma cópia anterior também capturou fixtures legadas e um teste de elegibilidade
antes das últimas correções; suas falhas e a repetição bem-sucedida estão
registradas, sem serem apresentadas como validação final.

## Permissões, lock e fronteira entre processos

Antes da consolidação, 86 testes de armazenamento, sessão, contratos e restart
passaram em 3,72s. A suíte final os inclui novamente. Ela cobre permissões
0700/0600 e proprietário, chave externa, links, chave incorreta, adulteração,
lock exclusivo entre processos, crash antes da substituição durável, restauração
sintética, preservação do journal e cancelamento/limpeza.

Um primeiro probe local com dois processos confirmou sessão sintética e journal
UNKNOWN após fechar o store do pai e abrir no filho. Depois da integração final,
outro probe persistiu sessão sintética e `JournalEntry` TERMINAL contendo
`order_snapshot` WIN e lucro `Decimal("0.8")`. O filho Python real, também UID
1000, recuperou exatamente o estado e o lucro e reidratou a projeção do executor
por `_remember`, `_accepted` e cache. Não fez `connect()` ou `orders.place()`.

O segundo probe confirmou `raw` vazio, chave externa 0600, diretórios 0700,
arquivos 0600, ciphertext sem marcadores sintéticos em texto puro e exit 0.
Chamadas de conexão por socket foram proibidas no próprio script. Seu diretório
de dados temporários foi removido ao terminar. O hash do script e os resultados
estão no relatório. Isso é evidência de persistência/reidratação entre processos,
complementada pelos testes offline de recuperação, não autenticação no servidor.

## Limites e recursos preservados

Esta validação cobre o snapshot identificado em Linux local WSL2. Não comprova
sessão nativa Linux, renovação natural de token, execução nativa por Linux,
reboot de VPS, operação como serviço ou produção. As observações nativas Windows
de consultas e ordens são evidências separadas. REAL continua fora do recorte.

A distribuição descartável usa
`%TEMP%/ebinex-linux-validation-855ns00j/wsl-install/ext4.vhdx`.
A última medição do VHD foi de aproximadamente 2,00 GB de tamanho lógico,
além da imagem Ubuntu de 391,5 MB, uv compactado de 24,7 MB e arquivos de
snapshot de alguns MB. Isso não representa a capacidade máxima do disco virtual.

Os artefatos foram preservados para revisão. Não foi executado
`wsl --unregister`, exclusão recursiva, shutdown global ou remoção de qualquer
distribuição. A limpeza futura deve visar exclusivamente o nome e o diretório
descartáveis acima, após conferir os destinos e dependências.
