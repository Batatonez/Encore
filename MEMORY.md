# MEMORY.md

Memória da conversa: o que o usuário pediu e decidiu, as preferências dele e o porquê das escolhas.
Entradas curtas e datadas (AAAA-MM-DD), a mais recente no fim. Atualize quando um worker terminar uma tarefa, quando terminar uma tarefa e antes de começar uma tarefa grande; commit e push logo depois.

## Preferências do usuário

## Decisões

- 2026-12-23: o nome do projeto é Encore.
- 2026-12-23: o agente que conversa com o usuário é sempre orquestrador e nunca mexe no código, em momento nenhum. Delega conforme a complexidade da tarefa.
- 2026-12-23: usar vários workers, Claude e OpenAI (pelo Codex). Fable proibido.
- 2026-12-23: modelos OpenAI do roteamento trocados para `gpt-6.2-sol` e `gpt-6.3-astra`, aqui e no claude-setup; `gpt-6-luna` continua.

## Histórico

- 2026-12-23: pedido inicial: app igual ao TinyTask, mais bonito, com configurações mais fáceis e perfis (salvar um macro com nome e voltar a ele quando quiser).
- 2026-12-23: claude-setup instalado.
- 2026-12-23: usuário aprovou começar a v1 em Python + PySide6 para Windows com a lista proposta.
- 2026-12-23: usuário decidiu que o Encore é portable (um exe só), sem instalador.
- 2026-12-23: usuário pediu logo nova para o app e o exe. Três modelos criam 4 cada, o `gpt-6.3-astra` julga sem saber o autor e o usuário escolhe entre as 5 melhores.
- 2026-12-24: usuário não gostou das 5 logos nem da paleta grafite, âmbar e vermelho. Recebeu 5 identidades novas (Cobrinha, Fliperama, Arara, Sapo, Bloco) para escolher.
- 2026-12-24: teste do usuário no Blox Fruits (Roblox): o clique só fazia efeito uns 4 s depois. Hipótese: o jogo só processa o clique quando o mouse se mexe. Correção: 1 px e volta em cada clique. Falta o usuário confirmar no jogo.
- 2026-12-24: usuário recusou as 5 identidades: não quer animais nem fundo colorido. Escolheu preto e branco (vermelho só no gravar) e logo de símbolo abstrato.
- 2026-12-24: usuário escolheu a logo 3 (três traços em degrau). Na revisão do ícone, o orquestrador viu que ela lembra as runas da SS e não publicou. Alternativas enviadas: 4 variações dela e a logo 1 (Dobra). Aguardando a escolha.
- 2026-12-24: usuário viu a comparação da logo 3 com o símbolo da SS e decidiu manter a logo 3. Decisão tomada: não reabrir o assunto sem ele pedir.
- 2026-12-24: usuário pediu a opção "Ao iniciar": uma parte que roda uma vez quando a repetição começa (exemplo: teleportar) e não se repete. Decisão do orquestrador: por perfil, escolhendo outro perfil já gravado. Pronto na `v1`.
- 2026-12-24: usuário relatou que o macro não vira a câmera no shift lock do Roblox. Causa provável: o jogo prende o mouse e o Encore só grava posição absoluta. Correção (movimento relativo por Raw Input) pronta na `v1`, falta o usuário confirmar no jogo; macros com câmera terão de ser regravados.
- 2026-12-24: usuário testou no jogo e achou "em geral bem legal". Pediu: reduzir o tamanho do exe (39 MB) e resolver travadas que pulam etapas do macro. Pronto na `v1`: exe de 26 MB e ações com no mínimo 35 ms, sem espremer.
- 2026-12-24: das ideias novas, o usuário quer o editor de ações (tem que ser bem fácil de configurar) e a sequência de perfis. Não quer: seguir a janela e anti-AFK. "Esperar uma cor" ele achou difícil de configurar; fica de fora.
- 2026-12-24: usuário relatou o app sem logo na barra de tarefas do Windows. Num Windows limpo (CI) a logo aparece certa: é atalho fixado ou cache do PC dele. Editor de ações em andamento na `task/024`; a sequência de perfis vem depois.
- 2026-12-24: editor de ações pronto na `task/024`, revisado e corrigido. Falta só o atraso do clique: o mínimo de 35 ms contava a partir do fim do envio, que leva de 7 a 45 ms no Windows (medido). Depois dele vem a sequência de perfis.
- 2026-12-24: editor de ações entrou na `v1`, com a correção do atraso dos cliques (311 testes no Windows). Começou a sequência de perfis na `task/027`: é um item da lista de perfis com passos "perfil + vezes".
- 2026-12-24: o usuário testou e reprovou: "isso ta uma bosta", ainda laga e pula várias etapas, logo antiga no app e barra de tarefas sem logo. Pediu para corrigir tudo o que está ou pode estar errado, com vários agentes ao mesmo tempo, "o mais otimizado possível, mas que ainda funcione direitinho". O peso do exe não incomoda. Não se sabe se ele abriu o exe novo: falta versão visível.
- Em paralelo: `task/027` sequência de perfis, `task/028` captura e repetição, `task/029` ícone e versão, `task/030` teste com jogo falso no Windows, e auditoria só de leitura. Suspeita principal: hook de mouse ligado o tempo todo passando pelo Python.
- 2026-12-24: o usuário contou que o personagem SEMPRE termina num lugar diferente, mesmo saindo do mesmo ponto, e pediu uma linha do tempo no editor (`task/032`). A versão nova só sai depois de passar no jogo falso (`task/030`).
- Auditoria do `gpt-6.3-astra`, principais achados: clique em shift lock 70 a 200 ms depois do giro sai como absoluto e pode girar a câmera; empurrões de 1 px em cada clique; atraso menor que 35 ms espreme teclas diferentes; retorno de SendInput ignorado; horário gravado é o do processamento; atalho de outro perfil engole a tecla na gravação. Vão para a `task/028`. Depois da `task/027`, corrigir em controller e store: `delete_profile` relê todos os perfis (trava mais de 1 s com perfil enorme), aviso de "salvo" mesmo com falha no disco, "Ao iniciar" ausente ignorado em silêncio, cópia da gravação anterior ao gravar por cima.
- 2026-12-24: o jogo falso (`task/030`) reproduziu a queixa no Windows. A gravação está certa; o erro é na repetição: PC livre 0,05% de erro de posição, PC lotado 1,38%, interface do Encore ocupada 2,47% e tecla até 94 ms errada. Causa provável: a thread do Player espera a interface (GIL) e o ajuste do relógio alonga a tecla apertada. Limites da régua: 3 ms na média, 8 ms no pior aperto, 0,75% de posição. Correção na `task/028`.
- Entraram na `v1`: sequência de perfis, Desfazer gravação e proteção dos arquivos (`task/033`), ícone nativo e versão visível (`task/029`). O exe agora é `Encore 1.0.exe`. A causa da barra sem logo no PC do usuário não foi provada.
- 2026-12-24: régua no uso normal (janela aberta, PC livre): tecla até 51,5 ms errada e posição 1,84% e 0,99% fora. O defeito acontece no uso comum. A suspeita do clique em shift lock puxar a câmera não se confirmou (giro inventado zero com o centro no mesmo lugar). Linha do tempo pronta na `task/032`, com 5 achados da revisão em correção.
- 2026-12-24: conserto da repetição (`task/028`) passou em duas rodadas da régua no Windows: pior tecla de 51,5 ms para 1,5 ms no uso normal, posição de 1,84% para até 0,07%. Uma das rodadas deixou giro sobrando no jogo que gira pelo cursor, em investigação. A revisão achou 7 problemas, em correção na `task/028`, que também recebe a `task/032` (linha do tempo, 399 testes no Windows). Só depois disso sai o link novo.
- 2026-12-24: `task/028` (repetição nova mais linha do tempo) passou em três rodadas no Windows, 455 testes em cada, pior tecla 1,9 ms e posição até 0,09%. O giro que sobrava era do jogo falso: ele erra igual sem o Encore. A revisão final achou 4 falhas graves em casos raros, em correção. De fora por decisão do orquestrador: modo do clique em macro antigo editado e tocado acima de 1x, e 253 teclas seguradas juntas.
- 2026-12-24: versão nova entregue ao usuário (execução 51511218350). O revisor não liberaria por 2 casos raros em macro antigo editado; o orquestrador liberou porque macro gravado na versão nova não passa por eles, e avisou o usuário para regravar.
- 2026-12-24: o usuário está longe do PC e testa a versão nova depois. Das ideias novas, aprovou "Regravar trecho" ("aquela timeline era justamente p isso") e "Tocar daqui". Recusou: atalho por perfil (não usaria muito), contador por cima do jogo, aviso ao acabar e compartilhar macro. Em andamento na `task/036`.
