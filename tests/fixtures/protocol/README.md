# Evidências documentais do protocolo

A [projeção do ciclo nativo de consultas](native-sdk-session-report-projection.json)
registra connect, histórico/candles, recuperação e restart protegido. É uma
execução curta, sem ordens, sem renovação natural e sem homologação Linux.

Estas projeções sanitizadas registram a investigação de 2026-11-13 em
`America/Sao_Paulo` (`UTC-03:00`). Horários de rede em UTC caem em 2026-11-14
para a mesma sessão local. Probes nativos de consultas foram acrescentados em
2026-11-14; publicação de ordens pelo SDK permanece bloqueada.

Os JSONs têm `documentary_only: true`. Eles preservam nomes de campos, tipos,
relações de correlação e horários selecionados, com sua proveniência. Não são
frames brutos nem respostas completas para testes de parser. Cada fonte distingue
observação de navegador, probe Python e inferência. A validação offline confere documentação e
referências; ela não reproduz tráfego nem inicia ordens.

| Arquivo | Conteúdo e limites |
| --- | --- |
| [client-source-reference.json](client-source-reference.json) | Referências nos bundles públicos, hashes disponíveis, clientes com heartbeat de 1s e 5s, alternativas REST e fórmulas da UI. Descoberta estática não comprova suporte do servidor. |
| [http-inventory.json](http-inventory.json) | Consultas e inventário de rotas, histórico por conta e candles BTCUSDX/M5; bordas, erros e paginação permanecem parciais. As afirmações individuais distinguem observação e fonte pública. |
| [assets-snapshot.json](assets-snapshot.json) | Resposta com 37 ativos e nove elegíveis OPTION; identidades dos nove e BTCUSDT preservadas. Os outros 27 símbolos não foram reconstruídos. Inclui caso ilustrativo sintético separado de modalidade ausente. |
| [realtime-projection.json](realtime-projection.json) | Inscrições, nomes de headers e envelopes `data.event/data.payload`; trocas IDXUSDT→BTCUSDX e M1→M5→M1. Eventos de livro não confirmam execução própria. |
| [demo-order-btcusdx.json](demo-order-btcusdx.json) | Primeira ordem TEST/OPTION/M1, BULL, valor 1, PENDING→OPEN→WIN; histórico confirmado pelo mesmo `clientOrderId`. |
| [demo-orders-idxusdt.json](demo-orders-idxusdt.json) | Duas ordens adicionais TEST/OPTION/M1, BEAR/LOSE e BULL/WIN; tipos por canal, agendamento e horários de chegada. Histórico conferido por `createdAtBrokerTime`, símbolo e direção, sem comparação direta dos valores originais de `clientOrderId`. |
| [ui-constraints.json](ui-constraints.json) | Textos decimais recusados com valor anterior mantido e cinco ciclos de bloqueio/liberação M1. Nenhum SEND decimal ou dentro da janela bloqueada; validação pelo servidor desconhecida. |
| [connection-lifecycle.json](connection-lifecycle.json) | Fechamento limpo após liquidação, CONNECT/CONNECTED, inscrições TEST, probe vazio de `order-ready` e retorno a HEALTHY. Heartbeat negociado e resume-ready não comprovados. |
| [connection-context.json](connection-context.json) | Observações de UI: seleção TEST, geração local e contraste entre iframe vazio no Paseo e gráfico funcional no Chrome. |
| [native-operation-surface-projection.json](native-operation-surface-projection.json) | Contagens nativas de ambientes, modalidades e timeframes; estruturas de parâmetros/filtros sem interpretação. Zero ordens. |
| [native-option-timeframe-market-projection.json](native-option-timeframe-market-projection.json) | Histórico e stream nativos M5/M15 em CRXUSDT, com amostra de transporte e validação pública separadas. Sem payload de execução. |

Cada arquivo tem cenário, `source_ids`, data com fuso, precisão temporal,
transformações e um objeto `projection`. As fontes correspondentes estão em
[catalog.json](../../../docs/protocol/catalog.json). `collected_at_precision:
"day"` usa meia-noite local como âncora documental da data conhecida; não afirma
que a captura aconteceu à meia-noite. Quando preservados, os instantes exatos
estão nas linhas da projeção. Uma projeção pode reunir referências estáticas,
observações e inferências, identificadas por `evidence_label` e pelas afirmações
individualizadas do catálogo; seu rótulo principal não promove todas as linhas
a evidência wire.

As fontes também delimitam `environments` e `modes`: listas vazias significam
contexto desconhecido. As capturas de tráfego retidas são TEST; as ordens são
OPTION/M1. A consulta de ativos preserva configurações das três modalidades,
incluindo retrações inativas, sem comprovar execução nelas. Fontes de UI e de
código público não validam comportamento wire ou operações REAL.

`source-reference` identifica referência pública; `observed projection` e
`observed UI projection` identificam projeções de observações; `inference`
identifica raciocínio limitado aos fatos; `synthetic illustrative row` identifica
um exemplo inventado para explicar uma regra. O caso sintético não representa
um ativo observado e não é fonte de prontidão. Não há ordens sintéticas
apresentadas como observadas.

Os aliases têm escopo por coleta. `client-order-demo-one-buy-1` e
`order-demo-one-buy-1` mantêm a correlação da primeira ordem; os pares
`client-order-demo-boundary-sell-2` / `order-demo-boundary-sell-2` e
`client-order-demo-boundary-buy-3` / `order-demo-boundary-buy-3` pertencem à
coleta complementar. Nenhum alias contém o identificador original. Conta,
subscription, message-id e destinos privados usam aliases ou parâmetros quando
retidos. Header `x-account-session-generation` foi observado pelo nome; seu
valor wire não foi retido. A geração 1 pertence ao estado local inspecionado.

Foram mantidos somente três envios demo, com zero envios REAL. Provas de
interação, credenciais, cookies, tokens, emails, IPs, saldos privados, IDs
originais e bundles inteiros não foram persistidos. `[REDACTED]` e descritores
de tipo são substituições documentais. A coleta não extraiu nem fabricou
`interactionProof`; sua aquisição suportada para SDK nativo permanece aberta.

O enquadramento SockJS, o caminho negociado, `/info`, fallbacks e valores de
`heart-beat` permanecem lacunas explícitas com critérios de resolução no
catálogo. Não se deve construir um URL `wss` trocando o esquema da base SockJS.
O teste de recuperação ocorreu depois da liquidação e não demonstra resultado
de envio ambíguo, idempotência ou autorização para repetir ordens.

Para validar somente estes contratos documentais na raiz do repositório:

```powershell
uv run python -m tools.validate_protocol_catalog
uv run python -m tools.validate_protocol_catalog --check-schema
```

O procedimento de coleta e seus limites estão em
[capture-workflow.md](../../../docs/protocol/capture-workflow.md).

## Evidências da sessão contínua

`browser-option-m5-order-projection.json` e
`browser-option-m15-order-projection.json` são projeções documentais separadas
das duas ordens TEST autorizadas. Preservam origem no navegador e tipos, com
IDs substituídos e prova redigida. Não demonstram envio Python sem prova.
Os testes de parser/diagnóstico usam exclusivamente dados sintéticos e ficam
em `tests/unit/test_expanded_order_contracts.py` e `test_expanded_order_probe.py`.

- `assets-continuous-session.json`: nova fotografia observada dos 37 ativos; seis
  elegíveis OPTION/M1, sem allowlist permanente.
- `continuous-session-design-summary.json`: resumo indireto do design; horários
  individuais e frames novos não foram reconstruídos.
- `native-proof-investigation.json`: fonte pública ativa e conclusão de aquisição
  nativa bloqueada, sem material de prova.
- `native-auth-probe.json`: spike Python anterior ? implementação do serviço.
- `native-*-report-projection.json`: consultas reais pontuais por etapa; somente
  estruturas, tempos, dados públicos e classificações seguras.
- `apply-demo-reconnect.json`: duas novas operações normais TEST, PENDING/OPEN/LOSE,
  em ativos diferentes na mesma vela e reconexão limpa posterior.

Nenhuma dessas projeções ? fixture de parser. Os codecs usam exclusivamente
[fixtures sintéticas separadas](../parsers/README.md). O runtime est? em implementação
parcial; ordens Python e modo VPS continuam sem homologação completa.
