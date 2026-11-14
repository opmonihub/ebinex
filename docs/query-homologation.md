# Homologação nativa de consultas TEST

O helper [native_query_probe.py](../tools/native_query_probe.py) é uma ferramenta
manual de consultas HTTP e SockJS/STOMP. Não publica ordens, não lê `.env` nem
reutiliza estado de navegador. A autorização de ordens continua bloqueada pela
ausência de um mecanismo suportado de `interactionProof`.

## Execução e evidência

Na raiz do projeto, com dependências de `uv.lock` preparadas:

```powershell
uv run python tools/native_query_probe.py --live-read-only --observe-seconds 3600 --sample-seconds 5 --report docs/protocol/native-sdk-session-60min-report.json
```

Email e senha são fornecidos exclusivamente em prompts ocultos de `getpass`.
Se o terminal não oferecer entrada oculta, a execução falha antes de aceitar
o fallback com eco. Não forneça segredos como argumento, variável de ambiente,
arquivo ou entrada que será capturada em logs. O diretório do relatório deve
existir e ser gravável. Sem `--live-read-only`, nenhum prompt é aberto.

O roteiro autentica, confirma TEST, consulta uma amostra limitada de histórico e
candles BTCUSDX/ETHUSDX, fecha o canal de consulta para observar uma reconexão e
somente então inicia a janela solicitada. Após a janela, desconecta e cria outra
instância do cliente com o armazenamento protegido e sem fornecer credenciais,
validando a sessão novamente no servidor. Esse restart é de instância no mesmo
processo; não comprova reinício do processo ou da máquina. A chave temporária
fica fora do diretório dos dados; os arquivos temporários são removidos ao sair
do contexto da execução. O snapshot de histórico não comprova ausência global
de ordens abertas na conta.

O padrão de compatibilidade continua sendo uma janela curta de seis segundos.
É necessário solicitar explicitamente `--observe-seconds 3600` para a janela de
uma hora. A duração aceita é finita, maior que zero e de até 86400 segundos; o
intervalo entre amostras é finito, maior que zero e de até 60 segundos.

## Restart protegido entre processos

O [native_process_restart_probe.py](../tools/native_process_restart_probe.py)
coleta a evidência adicional de restauração em outro processo Python. Execute
separadamente, após encerrar a janela contínua, para que um novo login não
interfira nela:

```powershell
uv run python tools/native_process_restart_probe.py --live-read-only --report docs/protocol/native-sdk-process-restart-report.json
```

O pai recebe email/senha por `getpass` oculto, cria uma chave aleatória externa
ao diretório de dados, autentica e confirma a consulta TEST. Ele desconecta e
libera a propriedade do armazenamento antes de iniciar o filho. O filho recebe
somente os caminhos de dados/chave e o opt-in; não recebe credenciais nem IDs
privados por argumentos, ambiente ou stdin. O ambiente herdado é limitado a
variáveis de sistema necessárias. Nenhum conteúdo de chave ou sessão é impresso.

O filho chama `auth.restore()` para verificar identidade e conta TEST cifradas
contra o servidor, conecta o canal de consulta sem credenciais, consulta o
inventário e encerra. O pai compara os PIDs em memória e publica somente
`different_process`, sem seus valores. `process_restart_confirmed` exige sucesso
do pai, restore/consulta do filho e processos diferentes. Esse experimento
comprova a fronteira entre processos, não reinicialização do sistema operacional.

A saída do filho aceita apenas booleanos e categorias enumeradas de falha. Saída
malformada, campos extras, erro de criação ou timeout são convertidos em
diagnósticos seguros; stderr não é propagado ao relatório. Timeout e cancelamento
encerram o filho e aguardam sua saída antes de liberar os arquivos temporários.
`--timeout-seconds` define o orçamento do pai e da espera pelo filho (padrão 60,
finito, maior que zero e no máximo 300 segundos). O filho também tem seu próprio
limite de 60 segundos para as consultas.

`temporary_storage_removed_after_run` só fica verdadeiro depois da saída
bem-sucedida de `TemporaryDirectory`. Uma falha de remoção mantém o campo falso.
O modo interno de restore também exige `--live-read-only` e nunca abre prompts
de credenciais. O helper não envia ordens nem observa renovação natural. Seus
testes de processos reais com respostas sintéticas, identidade divergente,
sanitização, timeout e cleanup são evidência offline; a execução nativa precisa
de relatório próprio antes de ser declarada homologada.

## Como interpretar o relatório

`stages.observation` registra o tempo realmente amostrado por relógio monotônico,
o pedido de duração, a conclusão ou interrupção, conexão, autenticação, TEST,
heartbeat, relógio, inscrições e handshake. `generation_offset` e
`generation_changes` são contadores relativos; IDs, URLs autenticadas, tokens,
cookies, conta, identidade, saldo e corpos de mensagens não são registrados.
`orders_ready` é registrado separadamente e não é requisito de consulta.

Os intervalos de indisponibilidade começam na primeira amostra sem os requisitos
de consulta e terminam na primeira amostra recuperada. São limites amostrados:
não medem com exatidão o início de uma falha entre amostras. A lista
`sampling_gaps` registra intervalos entre amostras maiores que duas vezes o
intervalo configurado, incluindo possíveis pausas do processo ou da máquina.
`recovery_count` conta transições amostradas de indisponível para disponível;
mudanças de geração também revelam reconexões que aconteceram entre amostras.

`continuous_60_minutes` só pode ficar verdadeiro após pelo menos 3600 segundos
reais de observação concluída, sem indisponibilidade amostrada, lacuna de
amostragem ou mudança de geração dentro da janela. A solicitação de uma hora,
uma janela parcial e os testes com relógio injetado mantêm esse campo falso.
Mesmo verdadeiro, o campo representa observação periódica, não garantia de
disponibilidade entre todas as amostras. O tempo de autenticação, consultas e
reconexão anteriores não integra a duração dessa janela.

`natural_renewal_observed` permanece falso: o helper não instrumenta um mecanismo
suportado de renovação de token. Manter a conexão por uma hora ou reconectar com
o mesmo token não prova renovação natural. O campo não afirma que o servidor
nunca renova uma sessão.

O arquivo é atualizado a cada amostra, na finalização e após a remoção do
armazenamento temporário. Durante a execução ele é parcial e a remoção ainda
não está confirmada. Ctrl+C na primeira interrupção cancela a observação,
preserva amostras seguras, encerra o cliente e deixa o contexto temporário. O
encerramento forçado do processo pode impedir essa limpeza; confira o resultado
final do filesystem em caso de erro de remoção. Não copie dados/chaves privados
para investigar o relatório.

## Estado da evidência

O [probe anterior](protocol/native-sdk-session-report.json) observou connect em
1299 ms, recuperação em 1206 ms e restauração protegida em 1198 ms sem novas
credenciais. A janela posterior foi de seis segundos; não satisfaz uma hora.
São amostras pontuais, sem percentis ou promessa de latência.

O [relatório da janela real](protocol/native-sdk-session-60min-report.json),
iniciada em 2026-11-14T10:25:19Z, registrou 3600,030 segundos e 719 amostras,
todas READY, sem indisponibilidade amostrada, lacuna de amostragem ou mudança de
geração. O maior intervalo entre amostras foi 5,064 segundos. A reconexão anterior
levou 1044 ms; depois da janela, a nova instância restaurou a mesma conta TEST em
997 ms, sem credenciais. O processo encerrou com sucesso e removeu seu diretório
temporário. Não houve renovação natural observada. Esses tempos são amostras,
sem garantia de latência ou disponibilidade entre amostras.

Esse relatório foi produzido pela versão do monitor que ainda não incluía o
estado READY na expressão de disponibilidade. A revisão independente conferiu
todos os estados registrados e confirmou READY em cada amostra; o monitor foi
corrigido com regressão offline. Isso não altera retroativamente os dados.

O relatório daquela hora usa outra instância no mesmo processo. O posterior
[teste entre processos](protocol/native-sdk-process-restart-report.json) confirmou
restauração em outro PID, sem credenciais no filho e com cleanup concluído.
Histórico limitado continua sem provar ausência global de ordens abertas; o
harness de ordens verifica separadamente PENDING/OPEN em todo o inventário e
timeframes anunciados antes de exercitar reconexão limpa.

Os testes dirigidos de limites, deadline monotônico, indisponibilidade,
recuperação e cancelamento usam amostras sintéticas identificadas. Eles não
enviam ordens nem autenticam. A equivalência Linux permanece descrita em
[linux-validation.md](linux-validation.md).
