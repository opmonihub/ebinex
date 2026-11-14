# Procedimento de coleta e sanitização

Este procedimento documenta como reproduzir uma investigação autorizada. Os
comandos de validação do [catálogo](README.md) são offline. Eles não iniciam
navegador, login, observador nem ordem. A entrega atual reutiliza exclusivamente
a investigação já descrita no [design](../../openspec/changes/archive/2026-11-14-catalog-ebinex-protocol/design.md),
de 2026-11-13 em `America/Sao_Paulo`; a aplicação do catálogo não repetiu ações demo.

## Preparação e ferramentas

1. Fixar o objetivo, contratos e ambiente da leitura; registrar ferramenta,
   versão disponível, horário com fuso e precisão do relógio. Consultar primeiro
   os contratos e perguntas abertas do catálogo para não ampliar o escopo.
2. Preferir respostas de rede estruturadas, DOM/accessibility snapshot e avaliação
   programática limitada aos campos permitidos. Captura de tela serve de apoio
   quando a UI não oferece estado estruturado. Para `agent-browser`, carregar
   `agent-browser skills get core` da instalação antes de escolher comandos;
   no Paseo, usar as ferramentas estruturadas de navegação/avaliação disponíveis.
3. Na leitura de fontes públicas, registrar URL, símbolo/função relevante,
   timestamp e SHA-256 do texto UTF-8 quando disponível. Não persistir o bundle
   inteiro. A ausência de hash deve aparecer como desconhecida, nunca inventada.
4. Usar a sessão autorizada já disponível ou um navegador temporário separado.
   Se não houver depuração para anexar, registrar a limitação. Não extrair sessão,
   ler `.env`, cofre, cookies, localStorage de autenticação ou arquivos de perfil;
   não copiar credenciais entre navegadores nem reiniciar silenciosamente o
   navegador pessoal. Se login for necessário, usar o fluxo normal autorizado,
   manual ou com automação explicitamente autorizada, sem persistir credenciais.
5. Não automatizar nem contornar CAPTCHA/2FA. Uma prova de interação exigida
   permanece requisito não resolvido até existir mecanismo suportado; não
   coletar seu valor, fabricar prova ou simular interação confiável.

Na coleta registrada, Brave não oferecia conexão de depuração. O Paseo permitiu
ler fontes e consultas, mas o iframe `Financial Chart` permaneceu vazio:
`transportConnected=true`, `orderChannelReady=true`, `chartReady=false`,
`chartLoadState=loading`. O Chrome controlado por `agent-browser` carregou o
gráfico e atingiu `HEALTHY`. A limitação do iframe não comprova falha da API;
o Chrome funcional tampouco comprova integração nativa Python. Nenhuma correção
foi aplicada ao site.

## Observação de leitura

1. Instalar, somente no contexto autorizado, um observador temporário que
   encaminhe HTTP/WebSocket/STOMP sem alterar payloads, respostas, botões,
   temporizadores ou decisões da aplicação. Guardar a função de remoção antes
   de instrumentar e limitar o buffer para não reter tráfego indefinidamente.
2. Projetar os dados em memória antes de qualquer persistência. Para HTTP,
   conservar origem, verbo, caminho parametrizado, nomes/tipos de query/header/body,
   status e estruturas permitidas de resposta. Conservar apenas os nomes de
   `Authorization` e `accountId`, sem valores originais.
3. Para STOMP, conservar comando, direção, destino normalizado, nomes de headers,
   envelope, evento, tipos e timestamps permitidos. Decodificar o escape `\c`
   de dois-pontos antes de substituir parâmetros. Separar SUBSCRIBE, UNSUBSCRIBE,
   SEND e MESSAGE, mesmo que compartilhem destino.
4. Substituir contas, ordens, subscriptions e nonces por aliases estáveis dentro
   do cenário. Usar aliases distintos por entidade e por coleta; manter as
   relações SEND → confirmação → evento → histórico quando elas foram retidas.
   O placeholder de `interactionProof` conserva somente existência/tipo do campo.
5. Conferir o contexto ativo da resposta: ambiente, alias da conta e geração.
   Registrar troca de conta, descarte/restauração de inscrições e o que não foi
   testado sobre mensagens atrasadas. Não mesclar resposta de geração antiga com
   a conta nova. `accountSessionGeneration=1` é estado local observado; o nome
   `x-account-session-generation` foi visto nas SUBSCRIBE de conta TEST,
   notificações e execute, inclusive na reconexão. O valor desse header não foi
   retido, e sua presença não comprova rejeição de eventos antigos pelo servidor.
6. Inspecionar somente leituras necessárias, por exemplo ativos, candles e
   histórico no contexto autorizado. Não testar omissão de headers, expiração,
   desafios ou limites por tentativas repetidas. Cada lacuna recebe critério de
   resolução e contratos afetados, em vez de gerar novas requisições automáticas.

As projeções em [fixtures/protocol](../../tests/fixtures/protocol/README.md) não
são frames brutos reproduzíveis de parser. Valores inventados para ilustrar
estrutura precisam de rótulo sintético e não podem sustentar uma afirmação de
tráfego observado. Não completar headers ou negociação perdidos com constantes
encontradas no bundle.

## Ações demo: autorização separada da leitura

Uma nova ação mutante requer autorização explícita e delimitada para aquela
investigação: ambiente TEST, símbolo, modalidade, timeframe, valor e quantidade
máxima de ações. Este documento e testes offline não concedem essa autorização.
Ordens REAL, transferências, depósitos e saques ficam fora deste procedimento.

Imediatamente antes de cada ação autorizada, confirmar por estado observável:
conta ativa TEST, alias/geração atuais e estáveis, símbolo e modalidade pretendidos,
valor, gráfico pronto, canal pronto e fase `HEALTHY`. A geração deve continuar a
mesma desde a observação dos pré-requisitos. Uma opção oculta chamada “Conta Demo”
no menu não confirma seleção; o login investigado iniciou em REAL, e a troca
explícita para TEST alterou a geração de 0 para 1. Se contexto estiver ausente,
REAL ou desatualizado, a ação permanece bloqueada.

Usar apenas interação normal e habilitada da UI. Não remover `disabled`, alterar
stores/payloads, forçar envio na janela bloqueada, publicar STOMP diretamente ou
enviar um decimal para testar o servidor. A UI pode bloquear por condições que
o coletor ainda não compreendeu. Após um clique, correlacionar o SEND e as respostas
antes de qualquer ação seguinte. Se a publicação ou resultado for ambíguo,
registrar estado desconhecido e buscar reconciliação autorizada; não repetir
automaticamente a ordem. Uma falha de automação só autoriza nova tentativa quando
a ausência de envio foi estabelecida, dentro do limite de ações já autorizado.

A reconexão registrada foi um fechamento limpo do socket observado, código 1000,
após a ordem estar terminal. Não foi falha durante envio nem teste de idempotência.
Uma investigação futura de reconexão deve manter essas condições e autorização
específicas; não interromper sessões ou ordens em andamento para preencher lacunas.

## Limites das observações existentes

- Foram três ordens TEST/OPTION/M1: uma BTCUSDX/BULL/WIN e duas IDXUSDT,
  BEAR/LOSE e BULL/WIN. A primeira foi conferida no histórico pelo mesmo
  `clientOrderId`; as duas complementares foram localizadas por
  `createdAtBrokerTime`, símbolo e direção. A projeção complementar não reteve os
  valores originais de `clientOrderId` para comparação direta com o histórico.
- O input recusou os textos `1.5`, `2.5`, `1,5` e `2.0`, conservando o inteiro
  anterior. Nenhuma ordem decimal foi enviada. Isso comprova filtragem na UI,
  sem evidência de rejeição ou normalização fracionária pelo servidor.
- O cliente usa limiar OPTION de 5 s, com relógio sincronizado; cinco ciclos M1
  mostraram bloqueio próximo dos 5 s finais antes da virada e liberação depois. O contador
  visual usa outro cálculo, e a amostragem não resolve o limiar em 1 ms. Não houve
  envio dentro do bloqueio. Tolerância de rede e validação pelo servidor são lacunas.
- Confirmação PENDING representa aceitação, com início agendado na próxima vela
  M1 e término na seguinte nas amostras. `createdAtBrokerTime`, horários agendados
  e chegada local dos eventos são relógios/marcos distintos; não derivar latência
  confiável nem substituir o horário da corretora pelo recebimento.
- O cliente legado cita heartbeat de 1 s; o provider ativo da sala configura 5 s.
  A sessão observou heartbeats, sem reter valores negociados. SockJS `/info`,
  transporte negociado, fallbacks, negociação STOMP, receipts/nonces e
  `resume-ready` permanecem parcialmente desconhecidos.

## Persistência e encerramento

Revisar a projeção antes de gravar: excluir senhas, tokens, cookies, JWTs, email,
IP, IDs originais, prova, extratos e URLs com valores secretos. Não salvar HAR
autenticado, screenshots contendo dados pessoais nem dumps integrais. Nomes de
parâmetros/headers e placeholders podem permanecer; o relatório de rejeição deve
mostrar somente ID/caminho de campo seguro, nunca o valor sensível detectado.

Em bloco de encerramento, remover observador, restaurar os wrappers originais,
cancelar timers/listeners de coleta e descartar buffers não sanitizados. Verificar
o contexto final e o estado terminal de ações autorizadas sem criar novas ações.
Fechar apenas o navegador temporário criado para a coleta, sem exportar sessão ou
credenciais; preservar o navegador do usuário. Na investigação existente, o
encerramento foi TEST/HEALTHY, ordens terminais, observadores removidos e Chrome
temporário fechado.

Adicionar ou atualizar fonte/afirmação/fixture com horário, precisão, ferramenta,
escopo e transformações; manter `unknown` quando a informação não foi retida.
Executar o [verificador e a comparação do schema](README.md#validação-offline)
sem rede/credenciais. A revisão de sanitização humana complementa as verificações
automáticas; ela não converte projeção documental em captura bruta ou prova de
suporte do SDK.

## Coleta durante apply de sessão contínua

Em 2026-11-14, agent-browser 0.37.1 abriu navegador temporário sem exportar sessão.
Login normal iniciou em REAL; somente após seleção observável TEST foram feitas
consultas e duas operações explicitamente limitadas a 1 por ativo BTCUSDX/ETHUSDX
em OPTION/M1. As duas terminaram LOSE. Não houve envio REAL, manipulação de UI,
extração de prova nem tentativa de forçar resultado. Após ambas terminais, o
socket observado foi fechado limpo e recuperou inscrições/ordem-ready.

Wrappers passivos guardaram somente campos permitidos, aliases e nomes de headers
em buffers limitados. Não houve HAR autenticado, screenshot pessoal ou bundle
salvo. Observadores/timers/listeners foram removidos e o navegador temporário
fechado. O payload de interactionProof foi reduzido ? presença do campo.

Consultas Python separadas usaram credenciais explícitas, com tokens somente em
memória. Relatórios registram login, principal verificado, conta TEST, saldo por
tipo, inventário, STOMP/receipts e histórico/mercado sem valores privados.
Rejeições de desafio não foram provocadas; testes sintéticos classificam 2FA e
CAPTCHA como intervenção, sem comprovar todos os códigos do servidor.

A fonte pública ativa monta prova com eventos/estado do navegador. Nenhum
mecanismo suportado de aquisição nativa foi identificado. As tarefas dependentes
de prova e publicação/homologação de ordens ficam pendentes; não fabricar
telemetria, reutilizar prova ou introduzir navegador no runtime para encerr?-las.
