# Fixtures

O diretório [protocol/](protocol/README.md) contém projeções documentais
sanitizadas da investigação HTTP/SockJS/STOMP e referências de cliente público.
Cada arquivo declara proveniência, cenário, horário/precisão e transformações.
Aliases preservam correlação dentro da coleta sem expor identificadores originais.

Essas projeções não são frames brutos que validam um parser de rede. Exemplos
sintéticos precisam de rótulo próprio e não constituem evidência de tráfego.
Replay e validação de estrutura são verificações offline, sem comprovar integração
Python, suporte REAL ou prontidão operacional do SDK.

O [catálogo](../../docs/protocol/README.md) referencia as evidências e valida os
caminhos offline; veja também [cobertura](../../docs/protocol/coverage.md) e
[coleta/sanitização](../../docs/protocol/README.md#atualizar-fontes). Não salvar HARs
autenticados, cookies, JWTs, senhas, provas, email/IP, identificadores pessoais ou
extratos reais. Novas ações demo exigem autorização explícita e contexto TEST
confirmado; nunca entram na suíte automática padrão.
