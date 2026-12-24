# STATUS

Memória entre sessões. Uma sessão nova lê este arquivo e o `MEMORY.md` antes de qualquer coisa. Atualize depois de cada tarefa, com commit e push.

## Pronto

- claude-setup instalado (regras, workers, skills e memória). 

## Em andamento

- v1 na branch `v1` (a4c1d78, execução 51511218350, 468 testes no Windows), com repetição nova, linha do tempo, sequência de perfis, Desfazer gravação e ícone. Entregue ao usuário para testar. Falta o merge na `main`, só depois de ele aprovar.
- "Tocar daqui" e "Regravar trecho" na linha do tempo, na `task/036` (Opus). Brief: só local; o pedido está no `MEMORY.md`.

## Próximo passo

- Ouvir o teste do usuário no Roblox: o personagem para no mesmo lugar? O ícone aparece na barra? Pedir para regravar os macros.

## Pendências

- Não usar `story.mjs` e `snapshot.mjs` da skill `unslop` até corrigir as falhas médias da revisão de segurança (path traversal, DNS rebinding, XSS na cópia salva). A correção é no claude-setup.
- O build no GitHub Actions testa entrada real e abre o exe no Windows. Só no PC do usuário: jogos, touchpad, escala 125%/150%, vários monitores, AltGr.
- Num container Linux novo, `test_ui.py` precisa das bibliotecas do Qt (libEGL, libGL, libxcb) e de `QT_QPA_PLATFORM=offscreen`. O app não roda de verdade no Linux.
- Limitações aceitas na v1: importar arquivo enorme congela a janela durante a leitura; com janela de administrador em foco, nem macro nem atalhos funcionam se o Encore não for administrador; entrada injetada por outros programas (AutoHotkey, acesso remoto) é ignorada; a posição da janela não é lembrada.
- Funções recusadas pelo usuário: seguir a janela, anti-AFK, esperar uma cor, atalho por perfil, contador por cima do jogo, aviso ao acabar, compartilhar macro.
- App sem logo na barra de tarefas: num Windows limpo aparece certa; falta o usuário refixar o atalho e confirmar.
- Limites conhecidos da câmera: um travamento do jogo acima de 0,25 s no meio do giro pode gravar um pedaço como posição; a ordem entre giro e clique pode variar em milissegundos se a thread de WM_INPUT atrasar.
- Macro antigo (sem `Event.locked`) editado: em casos raros, passar um giro para antes de um clique, em duas edições seguidas, ou tocar acima de 1x, pode tirar o clique do lugar (`encore/actions.py`, `_rebuilt`). Regravar resolve.
- Limites aceitos: Shift pode soltar alguns ms antes de uma tecla de menos de 35 ms; o botão do mouse pode durar mais que o gravado se outra ação estiver esperando.
- A régua (`tests/test_windows_game.py`) mede a repetição num jogo falso. As linhas "gira pelo cursor" variam por defeito do próprio jogo falso.
