# Log de delegação

Uma linha por tarefa delegada. Resultado: ok / refeito / subiu de nível.

## Ambiente

Modelos OpenAI testados no Passo 0 (`codex exec --ephemeral -m <modelo> "Responda apenas: OK"`):

| Data | Modelo | Funciona? |
|---|---|---|
| 2026-12-23 | `gpt-6-luna` | sim |
| 2026-12-23 | `gpt-6.1-sol` | sim |
| 2026-12-23 | `gpt-6-astra` | sim |
| 2026-12-23 | `gpt-6.2-sol` | sim |
| 2026-12-23 | `gpt-6.3-astra` | sim |

## Tarefas

| Data | Tarefa | Nível | Modelo | Resultado |
|---|---|---|---|---|
| 2026-12-23 | Trocar modelos OpenAI no Encore e no claude-setup (2 workers em paralelo) | 1 | `gpt-6-luna` | ok |
| 2026-12-23 | v1: tipos de dados e validação | 1 | `gpt-6-luna` | ok |
| 2026-12-23 | v1: armazenamento, gravador e reprodutor | 3 | `gpt-6.2-sol` | refeito (stop bloqueante, timer) |
| 2026-12-23 | v1: captura e reprodução (pynput) | 3 | `gpt-6.2-sol` | refeito (emergência, teclas estendidas) |
| 2026-12-23 | v1: exe, CI e README | 1 | `gpt-6-luna` | refeito (versão das actions) |
| 2026-12-23 | v1: teste com entrada real no Windows | 2 | `gpt-6-luna` | ok, achou bug nas setas |
| 2026-12-23 | v1: interface | 3 | Opus | ok |
| 2026-12-23 | v1: abrir o exe no build | 1 | `gpt-6-luna` | ok |
| 2026-12-23 | Revisão do motor e da captura | 3 | Opus | ok, 17 achados |
| 2026-12-23 | Revisão da interface | 3 | `gpt-6.2-sol` | ok, 11 achados |
| 2026-12-23 | Correções do motor e da captura | 3 | `gpt-6.2-sol` | ok, 2 ajustes pelo `gpt-6-luna` |
| 2026-12-23 | Correções da interface | 3 | Opus | ok, 1 ajuste pelo `gpt-6-luna` |
| 2026-12-24 | 12 logos (4 por modelo) | 2 | Opus, Sonnet, `gpt-6.2-sol` | recusadas pelo usuário |
| 2026-12-24 | Julgar as 12 logos | 2 | `gpt-6.3-astra` | ok |
| 2026-12-24 | 5 identidades novas (paleta e logo) | 2 | Opus | recusadas pelo usuário |
| 2026-12-24 | Medir atraso da repetição no Windows | 2 | `gpt-6-luna` | ok, player não atrasa |
| 2026-12-24 | Clique em jogos (Roblox) | 3 | `gpt-6.2-sol` | refeito (movimento após a soltura) |
| 2026-12-24 | Paleta preto e branco no app | 2 | Opus | ok |
| 2026-12-24 | 10 símbolos abstratos (5 por modelo) | 2 | Opus, `gpt-6.2-sol` | ok, usuário ficou com a logo 3 |
| 2026-12-24 | Julgar os 10 símbolos | 2 | `gpt-6.3-astra` | ok |
| 2026-12-24 | Aplicar a logo 3 no app e no ícone | 2 | `gpt-6.2-sol` | ok, mantida por decisão do usuário |
| 2026-12-24 | 4 variações da logo 3 | 2 | `gpt-6.2-sol` | ok, usuário ficou com a logo 3 |
| 2026-12-24 | Opção "Ao iniciar" por perfil | 2 | `gpt-6.2-sol` | ok |
| 2026-12-24 | Apagar o campo "Ao iniciar" quando travado | 1 | `gpt-6-luna` | ok |
| 2026-12-24 | Câmera com mouse preso (Raw Input) | 3 | Opus | refeito duas vezes (revisão e teste no Windows) |
| 2026-12-24 | Revisão da câmera | 3 | `gpt-6.2-sol` | ok, 5 achados, 4 corrigidos |
| 2026-12-24 | Ajustes finais da câmera | 1 | `gpt-6-luna` | ok |
| 2026-12-24 | Macro pulava etapas com PC ocupado | 3 | Opus | ok |
| 2026-12-24 | Reduzir o exe (41 para 26 MB) | 2 | `gpt-6.2-sol` | ok |
| 2026-12-24 | Editor de ações | 3 | Opus | refeito uma vez (4 achados da revisão) |
| 2026-12-24 | Revisão do editor | 3 | `gpt-6.2-sol` | ok, 4 achados |
| 2026-12-24 | Atraso acumulado nos cliques | 3 | `gpt-6.2-sol` | ok |
| 2026-12-24 | Auditoria de gravação e repetição | 4 | `gpt-6.3-astra` | ok, 37 achados |
| 2026-12-24 | Ícone, versão e nome do exe | 2 | `gpt-6.2-sol`, corte do `gpt-6-luna` | ok |
| 2026-12-24 | Sequência de perfis | 3 | Opus | ok, ajuste após revisão do `gpt-6.2-sol` |
| 2026-12-24 | Proteção dos arquivos e Desfazer gravação | 3 | `gpt-6.2-sol` | refeito uma vez (cache pesado) |
| 2026-12-24 | Jogo falso no Windows | 3 | Opus | ok, reproduziu o defeito |
| 2026-12-24 | Linha do tempo no editor | 3 | Opus | refeito uma vez (5 achados da revisão) |
| 2026-12-24 | Revisões da linha do tempo | 3 | `gpt-6.2-sol` | ok, 9 achados |
| 2026-12-24 | Captura e repetição novas | 4 | Opus | refeito duas vezes após revisão, pior tecla de 51 ms para menos de 2 ms |
| 2026-12-24 | Revisões da captura e repetição | 4 | `gpt-6.3-astra` | ok, três rodadas |
