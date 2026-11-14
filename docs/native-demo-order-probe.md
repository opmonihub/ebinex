# Diagnóstico experimental de uma ordem TEST

Este roteiro testa um contrato de ordem por transporte nativo do SDK. Não chama
`orders.place()`, não altera `orders_ready`, não implementa o requisito 8.2 e não
declara suporte de produção. O arquivo
[native_demo_order_probe.py](../tools/native_demo_order_probe.py) é separado do
runtime e da suíte padrão. Sua execução real depende da autorização explícita
para o diagnóstico delimitado; preparar ou testar o helper offline não envia
ordens.

O recorte é fixo: TEST, BTCUSDX, OPTION/M1, BULL, investimento de 1 unidade e no
máximo uma tentativa. A variação experimental omite totalmente `interactionProof`.
Não fabrica prova, não extrai estado do navegador e não presume que o servidor
aceitará o pedido sem esse campo.

## Resultado nativo observado

Em 14 de novembro de 2026, a execução autorizada publicou uma única ordem TEST
BTCUSDX, BULL, OPTION/M1, de 1 unidade, com `interactionProof` omitido. O
[relatório nativo](protocol/native-sdk-demo-order-report.json) registra aceitação,
resultado terminal **LOSE**, correlação exata por `clientOrderId` e confronto
positivo com histórico. O alvo de entrada **11:27:00 UTC** e o término
**11:28:00 UTC** foram confirmados, com duração de 60 segundos e sem divergência
do alvo. A execução concluiu com código de saída zero.

O preflight confirmou TEST, saldo suficiente da mesma conta e `asset` **USDT**
obtido da coleção nativa `/parameters`. `balance_label_is_wire_asset=false`
registra a diferença entre o rótulo USD do saldo no SDK e o ativo USDT enviado;
não houve conversão cambial. A fase final foi `observation_finished`, com
`transport_send_invoked`, `transport_send_returned`, `history_match`,
`timing_confirmed` e `native_test_confirmed` verdadeiros. O journal persistente
foi conferido pelo executor com uma única entrada TERMINAL, broker ID vinculado,
alvo aceito e duração 60; a tentativa continua bloqueada para replay. IDs e
conteúdos protegidos não integram este documento.

Antes dessa publicação, duas execuções foram interrompidas sem SEND durante a
validação de parâmetros. A primeira tratava incorretamente a resposta bruta como
dicionário da UI; a seguinte ainda restringia a moeda a USD. A projeção nativa
confirmou uma lista com um único `DEFAULT_COIN=USDT`, e as correções receberam
regressões offline. Nenhuma dessas interrupções criou tentativa de ordem no
journal; o executor confirmou esse estado antes da única publicação.

Essa amostra comprova que este pedido específico foi aceito sem prova pelo
transporte nativo durante o diagnóstico. Não comprova que a prova seja dispensável
em todos os cenários, nem homologa ordens REAL, outros ativos, PUT, outros valores,
timeframes ou recuperação após envio ambíguo. `public_orders_place_used=false`
permanece explícito: `orders.place()` continua não implementado e o gate de
produção 8.2 não foi alterado. Uma ordem aceita e liquidada por esse caminho
diagnóstico não conclui a homologação da API pública nem a mudança completa.

## Revisão sem credenciais ou rede

Os caminhos abaixo são exemplos; não apontam para dados existentes. O preview
somente grava um relatório sanitizado e não cria armazenamento nem lê a chave:

```powershell
uv run python tools/native_demo_order_probe.py --live-demo-order --allow-unverified-order-contract --environment TEST --symbol BTCUSDX --investment 1 --max-orders 1 --data-directory C:\PrivateData\ebinex-demo-once --key-file C:\SecureKeys\ebinex-demo-once.storage-key --report docs/protocol/native-demo-order-preview.json --preview
```

Para a execução autorizada, remova `--preview` e escolha outro arquivo de
relatório. A chave externa deve estar provisionada com 32 bytes aleatórios e
permissões privadas, conforme [protected-storage.md](protected-storage.md). Os
pais dos caminhos precisam existir; o ProtectedStore valida propriedade,
permissões, chave, índice e posse exclusiva. Email e senha entram somente por
`getpass` oculto. `.env` não é lido; credenciais não são argumentos nem logs.
Flags ausentes, REAL, outro símbolo, outro valor ou outro limite são rejeitados
antes dos prompts. O relatório deve estar fora dos dados, separado da chave e
sem aliases por symlinks/reparse points ou hard links.

## Proteções antes da publicação

O cliente autentica nativamente, confirma TEST no servidor e verifica ativo
OPEN, OPTION ACTIVE, M1, saldo suficiente e moeda compatível. `DEFAULT_COIN` deve
ser confirmado no `/parameters` autenticado, com accountId.
A resposta é uma coleção de registros `key`/`value`, que a UI transforma em
dicionário depois da consulta. Exige-se exatamente um registro DEFAULT_COIN com
valor USD ou USDT; não há fallback nem seleção de um duplicado. A projeção nativa
[do schema](protocol/native-parameters-schema-report.json) confirmou USDT. O
campo `Balance.currency` do SDK é atualmente um rótulo de apresentação USD,
enquanto DEFAULT_COIN determina `asset` no payload da ordem. Esses valores não
são comparados como se fossem o mesmo contrato: saldo precisa corresponder à
mesma conta TEST e ser suficiente. O relatório distingue essa igualdade como
diagnóstico e registra a fase operacional em caso de falha. Um candle
chega de uma nova assinatura pública `market.stream_candles()`; a cotação deve
corresponder ao minuto corrente do broker e ter no máximo dois segundos de idade
local. O preço é um número JSON finito positivo; `invest` é a string `"1"`.

O alvo é a próxima abertura M1. `candleEndTime` é a fronteira do minuto atual
mais dois minutos, equivalente ao alvo mais um minuto. O relógio do broker deve
estar fresco e preciso. O deadline do SDK já reserva cutoff mínimo de cinco
segundos, incerteza e orçamento de transporte; o helper exige ainda mais de um
segundo restante e limita o send inteiro a um segundo, incluindo espera pelo
lock de envio do transporte.

Listeners locais execute e TEST são efetivamente registrados antes dos bytes,
reutilizando o leitor único do supervisor. Identidade, conta, sessão, geração e
objeto de transporte ficam fixos. READY, heartbeat, relógio, inscrições e
handshake continuam obrigatórios, sem event gap. A mesma checagem é repetida
depois de persistir e reler DISPATCHING, imediatamente antes do send.

O supervisor normalmente impede SEND de ordens. Esse guard permanece intacto.
O diagnóstico usa explicitamente `WebSocketTransport.send()` do SDK com os
codecs SockJS/STOMP do próprio pacote. Esse transporte serializa writes pelo
seu lock interno. Isso é um caminho diagnóstico inferior à API pública de
ordens e deve ser tratado como tal no resultado, mesmo se a ordem for aceita.

## Journal, ambiguidade e correlação

Uma identidade de sinal fixa e um único UUID de cliente são persistidos no
ProtectedStore criptografado. O vínculo identidade/conta/TEST fica no namespace
de autenticação protegido. Qualquer tentativa já registrada, inclusive INTENDED,
UNKNOWN, ACCEPTED ou TERMINAL, impede nova execução nesse armazenamento. Mudança
de identidade/conta ou ausência do vínculo com journal conhecido também falha.
Não escolha outro diretório ou apague arquivos para repetir uma tentativa.

INTENDED e DISPATCHING são gravados antes de publicar; DISPATCHING é relido e
comparado integralmente antes dos bytes. Após qualquer resultado do transporte,
o estado conservador é UNKNOWN até observação positiva. Falhas de envio,
timeout e cancelamento nunca autorizam retry, cancelamento de ordem ou conclusão
NOT_SENT. Falha de persistência impede envio; falha ao salvar UNKNOWN preserva
DISPATCHING e continua bloqueando nova tentativa. Dados e chave permanecem no
disco ao encerrar, inclusive nos erros.

RECEIPT não significa aceitação. O helper exige `clientOrderId` exato, conta
TEST e intenção completa no execute ou `single_user_order`. Eventos de outra
identidade são ignorados. Erros de criação sem contrato autoritativo não são
promovidos a REJECTED. A observação limitada consulta histórico por identidade
exata, verifica broker ID quando conhecido e confronta a intenção. Ausência no
histórico permanece inconclusiva. Não há heurística por símbolo ou horário.

Uma ordem real com alvo divergente é preservada no journal; não é reenviada.
Terminal só pode resultar em `native_test_confirmed` após confronto com
histórico exato e confirmação do alvo/duração. Estados terminais não regridem
por histórico ainda atrasado. O acompanhamento termina em até aproximadamente
150 segundos após o envio; se não houver confirmação suficiente, o resultado
fica inconclusivo e o journal permanece bloqueante.

O relatório registra booleanos, status, categorias seguras, símbolo público e
horários. IDs, conta, identidade, saldo, URLs privadas, caminhos privados,
credenciais, prova e payload bruto são omitidos. `transport_send_invoked` não
confirma bytes recebidos ou ordem aceita. Código de saída zero na execução real
exige confirmação terminal pelo histórico com timing verificado e sem erro ou
interrupção. O preview sempre continua identificado como preview.

As verificações offline cobrem opt-in, limites, preview, persistência antes dos
bytes, readback, ambiguidade, cancelamento, recusa de replay, correlação e
preservação dos arquivos privados. Elas não comprovam aceitação nativa. Consulte
o [catálogo](protocol/README.md) para os contratos observados e suas lacunas.
