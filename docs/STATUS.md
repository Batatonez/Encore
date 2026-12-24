# STATUS

Memória entre sessões. Uma sessão nova lê este arquivo e o `MEMORY.md` antes de qualquer coisa. Atualize depois de cada tarefa, com commit e push.

## Pronto

- claude-setup instalado (regras, workers, skills e memória). 

## Em andamento

- v1 completa na branch `v1`, revisada e com as correções integradas. Falta o usuário testar no PC dele e o merge na `main`.
<!-- Trabalho sem commit ou worker que não terminou: o que falta e o que precisa ser refeito. -->

## Próximo passo

- Usuário testar no Roblox: opção "Ao iniciar", clique e câmera no shift lock (tudo na `v1`; macros com câmera precisam ser regravados); depois, merge da `v1` na `main`.

## Pendências

- Não usar `story.mjs` e `snapshot.mjs` da skill `unslop` até corrigir as falhas médias da revisão de segurança (path traversal, DNS rebinding, XSS na cópia salva). A correção é no claude-setup.
- O build no GitHub Actions testa entrada real e abre o exe no Windows. Só no PC do usuário: jogos, touchpad, escala 125%/150%, vários monitores, AltGr.
- Num container Linux novo, `test_ui.py` precisa das bibliotecas do Qt (libEGL, libGL, libxcb) e de `QT_QPA_PLATFORM=offscreen`. O app não roda de verdade no Linux.
- Limitações aceitas na v1: importar arquivo enorme congela a janela durante a leitura; com janela de administrador em foco, nem macro nem atalhos funcionam se o Encore não for administrador; entrada injetada por outros programas (AutoHotkey, acesso remoto) é ignorada; a posição da janela não é lembrada.
- Próximas funções, pedidas pelo usuário: editor de ações (bem simples) e sequência de perfis. Recusadas: seguir a janela, anti-AFK, esperar uma cor.
- App sem logo na barra de tarefas: num Windows limpo aparece certa; falta o usuário refixar o atalho e confirmar.
- Limites conhecidos da câmera: um travamento do jogo acima de 0,25 s no meio do giro pode gravar um pedaço como posição; a ordem entre giro e clique pode variar em milissegundos se a thread de WM_INPUT atrasar.
