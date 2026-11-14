# Diagnóstico e correção da execução M1

Pedido: retomar os problemas encontrados sob carga. Não há estratégia de entrada
necessária; usar ordens TEST simples e M1. Não repetir as dez identidades antigas.

## Etapas

- [x] Corrigir a lacuna de observabilidade: projeções sanitizadas de respostas
  execute/TEST no leitor existente, sem alterar semântica de aceite/rejeição.
- [x] Permitir diagnósticos explícitos de 1..50 tentativas e lotes 1..10;
  preservar prevenção de replay mesmo se o usuário reduzir os limites de uma rodada.
- [x] Verificar offline e comparar uma tentativa nova isolada com duas concorrentes.
  São no máximo três novas tentativas nesta investigação, dentro das quarenta
  ainda não iniciadas do orçamento original. Reavaliar após a evidência.
- [x] Após 1/1 confirmação isolada e 1/2 concorrente com evento de erro sem
  correlação, ampliar projeção para envelopes de texto e tipos fixos; conferir
  duas novas identidades concorrentes para classificar esse retorno. Total
  acumulado máximo até esta etapa: 15 das 50 tentativas autorizadas.
- [x] A segunda comparação concorrente confirmou 2/2. Prosseguir com as
  35 tentativas restantes em lotes de até dez, no mesmo orçamento autorizado;
  novo UNKNOWN interrompe os lotes seguintes e conserva os eventos diagnósticos.
- [x] Corrigir somente causas demonstradas, testar regressões e conferir nativamente
  quando possível. Registrar claramente o que foi corrigido e o que segue desconhecido.

Fechamento:50tentativas no total;31confirmadas19UNKNOWN. Após fila de admissão,
25aceitas/confirmadas(umaemreobservaçãoapósfalhajournal). As15últimaspassed=true,
sem erro. Origem do erro de journal anterior segue indeterminada; diagnóstico
ampliado e bloqueio corrigido. Não exceder o orçamento para buscar50confirmações.

## Proteções e evidências

Sessão e journal atuais preservados; TEST e investimento1, sem retries. Projeções
não registram payload, mensagem, IDs, conta, tokens ou variáveis locais. Hints
textuais viram categorias fixas e não constituem rejeição autoritativa. Overflow
do observador é explícito e interrompe novos envios. Testes usam tráfego sintético;
execução nativa continua manual com opt-in e confirmação por IDs/histórico.
