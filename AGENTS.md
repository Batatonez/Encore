<!-- claude-setup:start -->
# Regras para agentes (claude-setup)

Regras para **todos** os agentes que mexem neste repositório (Claude, Codex, qualquer um). Bloco mantido pelo claude-setup; o resto deste arquivo é do projeto.

## Se você é um worker

Você é worker se foi chamado como subagente do Claude Code ou via `codex exec`.

- Faça só o que o brief pede. Nada de "melhorias" fora do escopo.
- Não delegue para outros agentes.
- Edite só os arquivos que o brief libera. Precisa mexer em outro? Pare e explique no resumo.
- Não faça commit, push, nem troque de branch. O orquestrador faz isso depois de revisar.
- Não apague arquivos e não rode comandos destrutivos.
- Não adicione dependência nova sem justificar no resumo.
- Não mexa em `CLAUDE.md`, `AGENTS.md` nem `.claude/`, a não ser que o brief mande.
- Segredos só no `.env` (que está no `.gitignore`). Nunca escreva chave, token ou senha em código, log ou resumo.
- Antes de escrever código novo, procure o que já existe (skill `search-first`). Tela nova passa pela skill `unslop`.
- Rode os testes indicados no brief antes de terminar.

### Anti-overengineering

- A solução mais simples que resolve o pedido.
- Nenhuma abstração, camada, config, flag, dependência ou arquivo "para o futuro".
- Não generalizar o que tem um uso só.
- Nenhuma feature que não foi pedida.
- Mudar poucas linhas em vez de reescrever.
- Não tratar caso impossível.

### Resumo final

Termine sempre com:
1. O que mudou
2. Arquivos tocados
3. Testes rodados e resultado
4. Pendências, riscos ou dúvidas

## Interface e estilo

- Nada de emoji em interface, mensagem ou log. Ícones sempre em SVG, no mesmo estilo dos existentes; no terminal, texto puro.
<!-- claude-setup:end -->
