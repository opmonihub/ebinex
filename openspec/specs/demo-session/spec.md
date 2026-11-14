# demo-session Specification

## Purpose

Permitir autenticação Python e retomada de uma sessão protegida para a conta
de demonstração, com identidade verificável e ciclo de vida explícito.

## Requirements

### Requirement: Native authentication and TEST binding

The SDK SHALL autenticar sem navegador e verificar identidade e conta TEST no
servidor antes de habilitar operações deste recorte. Desafios CAPTCHA/2FA SHALL
produzir estado de intervenção necessária, sem bypass ou repetição ilimitada.

#### Scenario: Successful native startup
- **WHEN** credenciais válidas permitem login pelo Python
- **THEN** o SDK confirma a identidade e seleciona/verifica TEST
- **AND** a presença de um token isolado não libera envio de ordens

#### Scenario: Wrong environment or authentication challenge
- **WHEN** não é possível confirmar TEST ou o servidor exige desafio adicional
- **THEN** operações permanecem bloqueadas com erro ou estado tipado
- **AND** nenhuma ordem é enviada e nenhum desafio é contornado

### Requirement: Protected opt-in persistence

The SDK SHALL persistir sessão apenas por configuração explícita, com criptografia
autenticada, chave externa ao diretório dos dados, escrita atômica e permissões
privadas. SHALL NOT persistir senha ou usar fallback em texto puro.

#### Scenario: Safe session storage
- **WHEN** persistência está habilitada e uma sessão foi autenticada
- **THEN** o conteúdo protegido vincula identidade, conta, ambiente, versão e validade conhecida
- **AND** arquivos de dados não contêm a chave nem a senha

#### Scenario: Unsafe or unreadable storage
- **WHEN** a chave é ausente/incorreta, os dados são corrompidos, a versão é desconhecida ou as permissões são inseguras
- **THEN** a restauração falha com erro tipado antes de liberar operações
- **AND** o SDK não interpreta nem regrava o conteúdo como texto puro

### Requirement: Restore validates server state

The SDK SHALL validar a sessão restaurada no servidor antes de torná-la
operacional. Expiração ou revogação SHALL retirar prontidão e exigir renovação
verificada ou login com credenciais fornecidas explicitamente pelo consumidor.

#### Scenario: Restart with a valid session
- **WHEN** um novo processo restaura uma sessão válida do armazenamento protegido
- **THEN** confirma identidade e TEST e sincroniza o canal antes de aceitar entradas
- **AND** não exige novo fornecimento de senha se o servidor aceitar a sessão

#### Scenario: Session no longer valid
- **WHEN** o servidor rejeita uma sessão restaurada ou ativa
- **THEN** o SDK invalida seu uso e bloqueia entradas imediatamente
- **AND** sem mecanismo/credenciais válidos permanece aguardando intervenção

### Requirement: Explicit lifecycle and ownership

The SDK SHALL distinguir desconexão, invalidação local e revogação remota.
Desconexão SHALL preservar persistência válida quando habilitada. Invalidação
SHALL preservar tentativas não resolvidas. Armazenamento compartilhado SHALL
admitir somente um processo proprietário nesta versão.

#### Scenario: Disconnect and restart
- **WHEN** o consumidor desconecta um cliente com persistência habilitada
- **THEN** tarefas e transportes são encerrados sem apagar a sessão válida
- **AND** um próximo processo pode tentar restauração validada

#### Scenario: Competing owners or explicit invalidation
- **WHEN** outro processo já possui o armazenamento ou o consumidor invalida autenticação
- **THEN** o segundo proprietário é rejeitado ou o material local de autenticação é apagado, respectivamente
- **AND** registros de tentativas pendentes/desconhecidas não são apagados por invalidação
- **AND** revogação remota não é alegada sem confirmação de um contrato suportado

### Requirement: Secrets stay outside diagnostic output

The SDK SHALL omitir senhas, tokens, cookies, URLs autenticadas e dados pessoais
de logs, exceções, repr, fixtures e relatórios. SHALL NOT carregar `.env`
automaticamente nem depender de estado de autenticação do navegador.

#### Scenario: Authentication or persistence failure is reported
- **WHEN** ocorre erro HTTP, validação de credenciais ou falha de decriptação
- **THEN** a saída informa categoria e contexto operacional sem eco de valores privados
- **AND** o consumidor continua responsável por fornecer credenciais/chave por canal explícito
