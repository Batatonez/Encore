# STATUS

Memória entre sessões. Uma sessão nova lê este arquivo e o `MEMORY.md` antes de qualquer coisa. Atualize depois de cada tarefa, com commit e push.

## Pronto

- claude-setup instalado (regras, workers, skills e memória). Nenhum código ainda.

## Em andamento
<!-- Trabalho sem commit ou worker que não terminou: o que falta e o que precisa ser refeito. -->

## Próximo passo

- Confirmar com o usuário o escopo e a stack da v1. Proposta, ainda sem ok: Python + PySide6; gravar e repetir, perfis com atalho próprio, velocidade e repetição, tecla de emergência, contagem antes de gravar, exportar/importar.

## Pendências

- Decidir se troca `gpt-6.1-sol` por `gpt-6.2-sol` e `gpt-6-astra` por `gpt-6.3-astra` no roteamento (os cinco funcionam na conta).
- Não usar `story.mjs` e `snapshot.mjs` da skill `unslop` até corrigir as falhas médias da revisão de segurança (path traversal, DNS rebinding, XSS na cópia salva). A correção é no claude-setup.
- O gravador só pode ser testado de verdade no Windows; o ambiente na nuvem é Linux.
