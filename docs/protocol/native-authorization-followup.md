# Investigação adicional da autorização nativa

Coleta adicional em 2026-11-14, encerrada às 10:21 UTC. Esta etapa fez somente
pesquisas web e GETs públicos, sem autenticação, leitura de `.env`, inspeção de
sessão privada, coleta de prova, envio de ordens ou contato com terceiros.

## Resultado e evidência nova

Não foi identificado um contrato público suficiente para implementar aquisição
nativa suportada de autorização de ordens. Isso é uma limitação desta pesquisa,
não uma afirmação de inexistência universal de API ou de programa privado.
A tarefa 8.2 continua sem mecanismo verificado e este relatório não a conclui.

A novidade é uma menção oficial a APIs que precisa ser distinguida das
publicações oficiais sobre automação:

| Fonte primária recuperada pela pesquisa web | Evidência e limite |
| --- | --- |
| [Artigo sobre drawdown](https://blog.ebinex.com/drawdown-o-medo-secreto-que-destroi-carreiras-de-trading/) | Na seção sobre APIs e feeds de dados, o blog diz: “Ebinex disponibiliza APIs para desenvolvedores experientes.” O contexto é cálculo de drawdown e gestão de risco. Não apresenta endpoint, credenciamento, escopos ou contrato de autorização de ordens. |
| [Guia da plataforma](https://blog.ebinex.com/como-funciona-a-ebinex-guia-completo-da-plataforma/) | Publica restrições a ferramentas automatizadas para operar, simular atividade humana ou obter vantagem indevida. Não fornece uma exceção técnica documentada para integração TEST. |
| [Artigo sobre gestão de banca](https://blog.ebinex.com/golpe-do-gestor-de-banca-por-que-entregar-sua-conta-e-perigoso/) | Corrobora a política contrária a bots e sistemas que simulem atividade humana. É conteúdo editorial, não uma especificação de API. |

**Inferência:** a menção a APIs para dados não estabelece permissão nem suporte
para execução automatizada. A redação editorial sobre automação também não
determina, sozinha, se existe um programa específico de integração autorizada.
O caminho concreto a esclarecer é a API mencionada pelo próprio blog: qual seu
produto, documentação e escopo? Nenhum provider foi implementado com base nessa
menção.

## Proveniência e limites de atualização

As três páginas foram recuperadas como texto indexado de URLs do domínio oficial
`blog.ebinex.com` pela ferramenta de pesquisa web nesta coleta. O mecanismo
informou, respectivamente, publicação relativa de dez meses/um ano/três meses e
rastreio de duas semanas/um mês/um mês. Essas descrições são metadados do índice,
não datas exatas de edição nem confirmação de que o HTML atual é idêntico.

GETs diretos sem sessão para `https://ebinex.com/`, `https://app.ebinex.com/`,
`https://ebinex.com/robots.txt`, `https://ebinex.com/sitemap.xml` e para o artigo
de robôs no blog retornaram HTTP 403. A abertura web do site e desse artigo
também falhou; o artigo equivalente em inglês retornou 402 nessa ferramenta.
Não foram tentados desafios, uso de cookies ou outros meios de contornar essas
respostas. Os corpos atuais dessas páginas não foram obtidos nem hashados.

Buscas incluíram `site:ebinex.com` com `API`, `documentação`, `integração`,
`developers`, `desenvolvedores`, `interactionProof`, `sessionId`, `chave` e
`documentation`. Os resultados relevantes inspecionados não trouxeram um manual
de integração com execução. Resultados de domínios parecidos ou não confirmados
como oficiais, como `ebinextrader.com`, não foram usados como contrato.

## Código público: revalidação incompleta

O material anterior é
[native-proof-investigation.json](../../tests/fixtures/protocol/native-proof-investigation.json),
coletado em `2026-11-14T04:17:05.812Z`. O catálogo existente registra:

| Artefato público anterior | SHA-256 anteriormente registrado |
| --- | --- |
| `https://app.ebinex.com/assets/TraderoomPage-DDq1Srcy.js` | `51ee9d6680b318ed99951ee97946326c46f7c471b5525f1aea76330c52321a46` |
| `https://app.ebinex.com/assets/index-CSzZS2o4.js` | `4cf1311e6d4074ab55181a7c179c0d6d991dc4a600b5eac9f3e44f1d354ab1f8` |

Nesta etapa os GETs dessas duas URLs retornaram 403; a ferramenta web também não
conseguiu abri-las. Portanto **nenhum hash novo foi calculado e a versão ativa
atual não foi confirmada**. Os hashes acima são referências históricas locais,
não revalidação independente. A observação anterior do collector DOM e dos campos
de `interactionProof` permanece evidência anterior, não um achado desta etapa.

Uma coleta posterior revalidou os hashes dos dois bundles usando HTTPX e Brave.
O [diagnóstico comparativo](comparative-diagnosis.md) e seu relatório JSON
registram essa atualização e a diferença de resposta em urllib. Isso preserva
o resultado histórico desta etapa sem tratar o 403 como indisponibilidade geral.

## Lacunas técnicas que permanecem

| Questão necessária à aquisição suportada | Situação nesta coleta |
| --- | --- |
| Endpoint ou fluxo de credenciamento nativo para execução TEST | Não documentado nas fontes recuperadas. |
| Emissor e verificação da autorização/prova | Não verificados. |
| Vínculo com principal, conta TEST, sessão, conexão, intenção ou payload | Não verificado. Nomes de campos anteriores não estabelecem validação no servidor. |
| Validade, relógio autoritativo e tolerância temporal | Não verificados. Janela local de interação não equivale a TTL de autorização. |
| Uso único, replay e consumo em rejeição, timeout ou desconexão | Não verificados. Geração de identificador local não prova prevenção de replay. |
| Canal oficial para cliente sem DOM, eventos confiáveis ou prova do navegador | Não identificado nesta pesquisa. |

Nenhuma dessas lacunas foi testada por publicação de ordens, reutilização de
provas ou fabricação de telemetria. O SDK deve continuar falhando antes do envio
enquanto o mecanismo suportado não for estabelecido. Êxito anterior em login,
consultas ou STOMP não resolve esse requisito.

## Perguntas objetivas para a plataforma

Estas perguntas estão preparadas para eventual comunicação autorizada pelo usuário;
nenhuma mensagem foi enviada.

1. A API citada no artigo de drawdown é pública, de parceiros ou exclusivamente
   interna? Onde estão a documentação versionada e o processo de credenciamento?
2. Quais escopos permitem apenas dados e quais, se existentes, permitem ordens
   TEST/OPTION/M1 por cliente nativo, inclusive em Linux sem navegador? Existe
   autorização explícita para esse uso e qual política se aplica ao ambiente TEST?
3. Se execução for suportada, qual mecanismo oficial substitui ou fornece a
   autorização hoje representada por `interactionProof`, sem simular interação?
4. A autorização se vincula a quais elementos: principal, conta, ambiente,
   sessão/conexão, `clientOrderID`, ativo, direção, valor e vela alvo?
5. Qual é sua validade, qual relógio a determina e em que ponto ela é consumida?
   Rejeição, timeout ou perda de confirmação consomem a autorização?
6. Quais garantias autoritativas existem para replay, deduplicação e consulta de
   resultado ambíguo por identidade estável, sem nova tentativa financeira?
7. Existe endpoint não financeiro de diagnóstico ou sandbox documentado para
   verificar autorização e seus vínculos antes de qualquer ordem?

A projeção sanitizada desta coleta está em
[native-authorization-followup.json](../../tests/fixtures/protocol/native-authorization-followup.json).
Não é fixture de parser, captura de tráfego autenticado nem homologação operacional.
