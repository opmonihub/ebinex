# Fixtures

O diretório `tests/fixtures/parsers/` contém fixtures sanitizadas de respostas
HTTP e SockJS/STOMP usadas pelos testes offline.

Exemplos sintéticos precisam de rótulo próprio e não constituem evidência de
tráfego. Replay e validação de estrutura são verificações offline, sem comprovar
integração Python, suporte REAL ou prontidão operacional do SDK.

Veja também [cobertura](../../docs/protocol/coverage.md). Não salvar HARs
autenticados, cookies, JWTs, senhas, provas, email/IP, identificadores pessoais ou
extratos reais. Novas ações demo exigem autorização explícita e contexto TEST
confirmado; nunca entram na suíte automática padrão.
