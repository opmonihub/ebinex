# Arquitetura do SDK Ebinex

## Objetivo desta entrega

Scaffold de uma biblioteca Python independente, consumível por scripts, serviços e,
futuramente, uma extensão. O scaffold não autentica nem envia ordens à Ebinex.

## Organização

```text
src/ebinex_sdk/
  client.py          Fachada pública e ciclo de vida
  config.py          Configuração e credenciais
  exceptions.py      Erros públicos
  models/            Contas, ativos, candles, sessões e ordens
  services/          Interfaces de autenticação, contas, mercado e ordens
  transports/        Contratos HTTP e WebSocket
  protocols/         Pontos de implementação de SockJS e STOMP
tests/
  unit/              Validações e contratos offline
  integration/       Futuros testes contra a corretora, ativados explicitamente
  fixtures/          Evidências documentais sanitizadas; futuros frames de parser
examples/            Exemplos de configuração e do contrato planejado
docs/protocol/       Catálogo, schema, cobertura e procedimento de coleta
tools/               Modelos e verificação offline do catálogo, fora do runtime
```

O cliente reúne `auth`, `accounts`, `market` e `orders`. Os serviços recebem a
mesma configuração e usarão transportes compartilhados. Os transportes cuidam de
I/O; SockJS/STOMP cuidam do enquadramento das mensagens; os serviços traduzem o
contrato da corretora para modelos do SDK.

## Escolhas iniciais

- Python 3.11+, `asyncio`, HTTPX, websockets e Pydantic 2.
- Layout `src`, distribuição `ebinex-sdk`, importação `ebinex_sdk`.
- Conta `TEST` como ambiente inicial; seleção de conta será implementada por serviço.
- Valores monetários com `Decimal` e datas públicas com informação de fuso.
- Sem dependência de navegador, interface gráfica ou servidor HTTP no núcleo.
- Credenciais e tokens usam campos secretos e ficam fora dos arquivos versionáveis.
- Funcionalidades pendentes levantam `FeatureNotImplementedError`; não há respostas simuladas.
- Estratégias e indicadores pertencem aos consumidores do SDK.

## Evidência levantada

O login no navegador foi validado. A autenticação por um cliente Python ainda não
foi validada. O cliente público da plataforma consultado usa HTTP para login e
consulta de ativos, e SockJS/STOMP para eventos em tempo real.

- API HTTP observada: `https://api.ebinex.com`.
- Base SockJS observada: `https://ws.ebinex.com/ws`.
- Ativos: `/orders/availableSymbols`.
- Tempos de operação: configuração `configModes` de cada ativo/modalidade.

O [catálogo verificável](protocol/README.md) preserva essas observações por fonte,
horário, precisão, tipo de evidência, ambiente e modalidade. Há também projeções
de três ordens TEST/OPTION/M1 enviadas pelo navegador, estados PENDING/OPEN/WIN/LOSE
e uma reconexão limpa após liquidação. Isso não valida autenticação, negociação
SockJS/STOMP ou envio de ordens por Python, nem suporte REAL. O mecanismo suportado
para `interactionProof` e a reconciliação de resultados ambíguos bloqueiam ordens
nativas. Os detalhes e lacunas por operação estão na [cobertura](protocol/coverage.md).

Essas observações não constituem documentação oficial da API e precisam ser
revalidadas antes da implementação de cada integração. O payload observado no
navegador é evidência documental; o scaffold não o implementa nem publica ordens.

## Separação entre investigação e runtime

`docs/protocol/catalog.json` é o manifesto estruturado. Seus modelos e o verificador
ficam em `tools/`, com schema JSON gerado dos mesmos modelos; não importam um
navegador para `src/ebinex_sdk/` nem implementam I/O do SDK. A validação estrutural,
a validação por Python e a prontidão são dimensões distintas. Um catálogo parcial
pode ser estruturalmente válido e continuar bloqueado para integração.

As [fixtures documentais](../tests/fixtures/protocol/README.md) mantêm proveniência
e aliases sem dados privados. Elas não são capturas brutas suficientes para testar
um parser SockJS/STOMP. Futuras fixtures de parser devem declarar sua natureza e
origem; exemplos sintéticos não provam tráfego observado. O
[workflow de coleta](protocol/capture-workflow.md) limita instrumentação temporária
e ações demo autorizadas; testes padrão permanecem offline e não criam ordens.

O iframe vazio no Paseo e o Chrome com gráfico funcional delimitaram o ambiente
de coleta. `transportConnected`, canal de ordens pronto e gráfico pronto têm
critérios separados. O cliente legado cita heartbeat de 1 s e o provider ativo
configura 5 s; nenhum valor negociado do servidor foi retido. Constantes de
cliente e estado do navegador não substituem contratos de prontidão do SDK.

Referência pública consultada:
[cliente da Ebinex](https://app.ebinex.com/assets/index-CSzZS2o4.js).
