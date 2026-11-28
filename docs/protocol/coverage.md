# Cobertura

[Índice](../README.md) · [API](../api-reference.md) · [Diagnóstico](../troubleshooting.md)

| Escopo | Suporte atual |
| --- | --- |
| Autenticação TEST | Login, confirmação de identidade/conta e restauração protegida no servidor |
| Contas | Listagem, seleção TEST e saldo; REAL somente inspecionável |
| Mercado | Inventário dinâmico e snapshot de suporte por conta, ativo, modalidade e timeframe |
| OPTION M1/M5/M15 | Candles históricos, stream e execução TEST com opt-in e journal (M1 homologado nativo; M5/M15 observados no navegador com mesmo contrato) |
| Gráfico M30/H1/D1 | Candles históricos HTTP (`limit` até 2000); H4 retorna HTTP 500 e permanece recusado; sem stream ou execução |
| Relatórios `/report/*` | `orders.report`, `orders.filters`, `orders.stats`, `orders.revenue` e `orders.composition` em TEST |
| Retrações | Sem contrato de execução liberado (INACTIVE) |
| Perfil e logout remoto | `FeatureNotImplementedError` |
| Ticker e livro | `FeatureNotImplementedError` |
| REAL | Seleção e execução recusadas |

## Limites da validação

Consultas, conexão, recuperação e restauração têm amostras nativas TEST.
A homologação pública limitada confirmou duas ordens M1 por identidade, intenção,
conta, agenda e histórico. Uma hora de consultas teve 719 amostras READY, sem
indisponibilidade amostrada e sem ordens; não comprova continuidade de stream ou
renovação natural de token. Linux teve validação de um snapshot offline, sem
sessão ou execução nativa na corretora.

A investigação de carga concluiu 50 tentativas: 31 confirmações terminais e
19 UNKNOWN anteriores à correção de concorrência. Depois da correção, 25/25
foram confirmadas, uma em reobservação após erro de journal. As últimas quinze
concluíram sem erros técnicos. Uma carga limpa de cinquenta não foi certificada;
a causa da falha de I/O anterior segue indeterminada. Os problemas relevantes
estão no [diagnóstico](../troubleshooting.md#problemas-conhecidos).

Operações M5/M15 observadas no navegador não homologam envio Python. Doji,
rejeição autoritativa e renovação natural de token não foram provocados.
Ausência no histórico não prova ausência de publicação. Sucesso offline não é
integração real nem garantia de disponibilidade ou suporte oficial da plataforma.
