# STATUS

Memória entre sessões. Uma sessão nova lê este arquivo e o `MEMORY.md` antes de qualquer coisa. Atualize depois de cada tarefa, com commit e push.

## Pronto

- claude-setup instalado (regras, workers, skills e memória). 

## Em andamento

- v1 completa na branch `v1`, revisada e com as correções integradas. Falta o usuário testar no PC dele e o merge na `main`.
<!-- Trabalho sem commit ou worker que não terminou: o que falta e o que precisa ser refeito. -->

## Próximo passo

- Usuário confirmar a correção do clique no Roblox e escolher a identidade; aplicar a paleta e a logo (arquivos em `.orchestrator/identidade/`, fora do git); depois, merge da `v1` na `main`.

## Pendências

- Não usar `story.mjs` e `snapshot.mjs` da skill `unslop` até corrigir as falhas médias da revisão de segurança (path traversal, DNS rebinding, XSS na cópia salva). A correção é no claude-setup.
- O build no GitHub Actions testa entrada real e abre o exe no Windows. Só no PC do usuário: jogos, touchpad, escala 125%/150%, vários monitores, AltGr.
- Num container Linux novo, `test_ui.py` precisa das bibliotecas do Qt (libEGL, libGL, libxcb) e de `QT_QPA_PLATFORM=offscreen`. O app não roda de verdade no Linux.
- Limitações aceitas na v1: importar arquivo enorme congela a janela durante a leitura; com janela de administrador em foco, nem macro nem atalhos funcionam se o Encore não for administrador; entrada injetada por outros programas (AutoHotkey, acesso remoto) é ignorada; a posição da janela não é lembrada.
- Ideias para a v2: editor de ações, coordenada relativa à janela, esperar uma cor, agendar e encadear macros.
