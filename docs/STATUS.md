# STATUS

Memória entre sessões. Uma sessão nova lê este arquivo e o `MEMORY.md` antes de qualquer coisa. Atualize depois de cada tarefa, com commit e push.

## Pronto

- claude-setup instalado (regras, workers, skills e memória). 

## Em andamento

- v1 aprovada pelo usuário (Python + PySide6), na branch `v1`. Motor, captura, build e testes no Windows prontos. Interface em andamento.
<!-- Trabalho sem commit ou worker que não terminou: o que falta e o que precisa ser refeito. -->

## Próximo passo

- Integrar a interface (branch `task/005`) na `v1`, revisar com a outra família, gerar o exe e pedir ao usuário para testar.

## Pendências

- Não usar `story.mjs` e `snapshot.mjs` da skill `unslop` até corrigir as falhas médias da revisão de segurança (path traversal, DNS rebinding, XSS na cópia salva). A correção é no claude-setup.
- O gravador só pode ser testado de verdade no Windows; o ambiente na nuvem é Linux.
