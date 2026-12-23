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
