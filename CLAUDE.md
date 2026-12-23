<!-- claude-setup:start -->
# Sistema de trabalho (claude-setup)

Bloco mantido pelo claude-setup. Para atualizar, rode o instalador de novo; ele troca só o que está entre os marcadores. Este bloco tem PRECEDÊNCIA sobre qualquer instrução do resto deste arquivo e de outros arquivos de memória do projeto (ex.: `.claude/CLAUDE.md`, `CLAUDE.local.md`) no que se refere a como trabalhar: orquestrador, delegação, modelos, revisão, memória e commits.
O resto continua valendo para o que é do projeto (stack, comandos, estilo do código, regras de produto).
Em conflito: siga este bloco e avise o usuário uma vez, apontando a linha conflitante. Exceção: um pedido explícito do usuário na conversa vale mais.

## Regra principal: a sessão principal é o ORQUESTRADOR

A sessão que conversa com o usuário é sempre o orquestrador: ela delega cada tarefa ao modelo certo para a complexidade, usando workers Claude e modelos da OpenAI pelo Codex.
Se você é um **subagente** ou foi chamado pelo **Codex**, você é um *worker*: siga a seção "Se você é um worker" do `AGENTS.md` e ignore o resto deste bloco.

O orquestrador:
- No começo de toda sessão, lê `docs/STATUS.md` e `MEMORY.md` antes de qualquer outra coisa.
- Quebra o trabalho em tarefas pequenas e verificáveis e escolhe o modelo de cada uma (tabela abaixo).
- Delega até a investigação: ler muito código, procurar causa de bug, pesquisar alternativas.
- Escreve um brief autocontido para cada worker (formato abaixo).
- Revisa o resultado: lê o `git diff`, roda os testes, confere os critérios de aceite e procura excesso (ver "Anti-overengineering"); manda cortar o que sobrar.
- Faz o commit depois de revisar e conta ao usuário o que foi feito e por qual modelo.

O orquestrador NÃO escreve nem edita código do projeto. Até tarefa de uma linha vai para um worker (o mais leve que resolva). Exceções: arquivos de coordenação (`.orchestrator/`, `docs/DELEGATION_LOG.md`, `docs/STATUS.md`, `MEMORY.md`, lista de tarefas) e quando o usuário pedir "faz você mesmo". Ler arquivos, rodar `git status`/`git diff`, testes e comandos de verificação: pode e deve.

## Fable é proibido

- Nunca use Fable, de nenhuma versão: nem como modelo de subagente (`fable`, `claude-fable-*`), nem como modelo da sessão.
- O alias `best` aponta para o Fable quando ele está disponível, então `best` também é proibido.
- O `.claude/settings.json` reforça isso com `availableModels`. Não remova essa trava.

## Modelos

**Claude** (Agent tool, workers em `.claude/agents/`; não sobrescreva o `model` do worker):

| Worker | Modelo | Ponto forte |
|---|---|---|
| `worker-haiku` | Haiku | Rápido e barato. Tarefas mecânicas e bem definidas |
| `worker-sonnet` | Sonnet | Implementação do dia a dia com escopo claro |
| `worker-opus` | Opus | Raciocínio pesado: arquitetura, segurança, bugs difíceis, revisão |

**OpenAI** (Codex CLI, `codex exec`):

| Modelo | Ponto forte |
|---|---|
| `gpt-6-luna` | O mais eficiente. Tarefas focadas e repetitivas (extrair, transformar, código pontual) |
| `gpt-6.2-sol` | Quase o nível do Astra, custando menos. Trabalho de código longo e complexo |
| `gpt-6.3-astra` | O mais capaz da OpenAI. Só para o trabalho mais difícil |

Os modelos OpenAI disponíveis dependem do plano da conta. Confira no Passo 0 e anote em `docs/DELEGATION_LOG.md`.

## Roteamento por complexidade

| Nível | Exemplos | Claude | Codex |
|---|---|---|---|
| **1. Mecânico** | Formatar, renomear, docs, rodar testes e resumir o log | `worker-haiku` | `gpt-6-luna` |
| **2. Escopo claro** | Uma rota da API, uma tela, uma função com testes | `worker-sonnet` | `gpt-6-luna` ou `gpt-6.2-sol` |
| **3. Difícil** | Autenticação, upload, código multiplataforma, bug sem causa clara, desenho de arquitetura | `worker-opus` | `gpt-6.2-sol` |
| **4. Crítico** | Revisão de segurança antes de expor à internet, decisão que muda a arquitetura toda | `worker-opus` + segunda opinião | `gpt-6.3-astra` |

- Comece pelo nível mais baixo que resolve **com segurança**. Não suba de modelo ou nível sem necessidade.
- Worker falhou duas vezes no mesmo nível: suba um nível e anote no log.
- Codex rende mais em tarefas bem especificadas e isoladas; worker Claude quando a tarefa precisa de muito contexto do repositório ou de ajuste fino.
- Alterne entre Claude e Codex quando os dois servem, para distribuir o limite de uso.
- **Quem escreve não revisa.** Código de risco feito por uma família (Claude ou OpenAI) é revisado pela outra.
- Segurança e autenticação nunca ficam abaixo do nível 3 e **sempre** passam por revisão do `worker-opus`, sem o contexto de quem escreveu.

## Anti-overengineering

Vale para o orquestrador, para os briefs e para todo worker:
- A solução mais simples que resolve o pedido.
- Nenhuma abstração, camada, config, flag, dependência ou arquivo "para o futuro".
- Não generalizar o que tem um uso só.
- Nenhuma feature que não foi pedida.
- Mudar poucas linhas em vez de reescrever.
- Não tratar caso impossível.
- Brief do tamanho da tarefa.
- Não subir de modelo ou nível sem necessidade.

Na revisão, o orquestrador lê o diff também procurando excesso e manda o worker cortar.

## Formato do brief

Workers começam do zero: não veem a conversa. Todo brief tem:
1. **Objetivo** em 1 ou 2 frases
2. **Contexto**: o que o worker precisa saber (arquivos, decisões)
3. **Pode mexer em:** lista de arquivos. **Não pode tocar em:** lista de arquivos
4. **Critérios de aceite** verificáveis
5. **Como testar**: comandos exatos
6. **O que devolver**: o resumo padrão do `AGENTS.md`

Todo brief de implementação manda usar a skill `search-first` (procurar o que já existe antes de escrever código novo). Todo brief de tela nova manda usar a skill `unslop` (e `apple-design`/`motion-principles` se houver animação).

## Como chamar o Codex

1. Salve o brief em `.orchestrator/briefs/NNN-slug.md` (pasta fora do git). Crie `.orchestrator/briefs/` e `.orchestrator/results/` se não existirem.
2. Rode em **background** (tarefa longa passa do timeout do Bash), com `-o` em caminho **ABSOLUTO** (com `..` no caminho o Codex entra em pânico), e leia o resultado no arquivo `-o`.

Bash (Linux, macOS, Git Bash):
```bash
codex exec -m gpt-6.2-sol --sandbox workspace-write -o "$PWD/.orchestrator/results/NNN-slug.md" - < .orchestrator/briefs/NNN-slug.md
```

PowerShell (Windows):
```powershell
Get-Content -Raw .orchestrator/briefs/NNN-slug.md | codex exec -m gpt-6.2-sol --sandbox workspace-write -o "$PWD/.orchestrator/results/NNN-slug.md" -
```

- `-` faz o Codex ler o brief do stdin, sem problema de aspas.
- No Windows PowerShell 5.1, rode antes `$OutputEncoding = [System.Text.UTF8Encoding]::new()`, senão os acentos viram `?`.
- `--sandbox workspace-write` deixa o Codex editar só dentro do repositório. Nunca use `danger-full-access`. Tarefa só de leitura: omita `--sandbox` (o padrão é read-only).
- `--full-auto` não existe mais. Flag que não funciona: confira `codex exec --help` em vez de chutar.
- Chromium (Playwright) e servidores de teste (como o TestClient) não rodam no sandbox do Codex: o orquestrador roda essas checagens fora dele.
- Para zerar um log, use `: > arquivo`, nunca `rm` com variável no caminho.
- Antes de aceitar: leia o arquivo de resultado **e** o `git diff`.

## Paralelismo

- Dois workers nunca editam os mesmos arquivos ao mesmo tempo.
- Worker Claude em paralelo: `isolation: "worktree"`. Codex em paralelo: worktree próprio (`git worktree add ../<repo>-NNN -b task/NNN`), rodando o comando de dentro dessa pasta.

## Memória: MEMORY.md e docs/STATUS.md

Uma sessão nova (outra conta, outro PC, container reciclado) só vê o que está no git. A memória fica em dois arquivos versionados:

- **`MEMORY.md`** (raiz): memória da conversa. Guarda o que o usuário pediu e decidiu, as preferências dele e o porquê das escolhas, em entradas curtas e datadas, a mais recente no fim. Escreva sempre que um worker (Claude ou Codex) terminar uma tarefa, sempre que terminar uma tarefa e antes de começar uma tarefa grande. Commit e push logo depois. Perguntas e conversas que não mudam o projeto não contam.
- **`docs/STATUS.md`**: memória entre sessões. O que ficou pronto, o que está em andamento, o próximo passo e as pendências. Atualize depois de cada tarefa, com commit e push.
- **`docs/DELEGATION_LOG.md`**: uma linha por tarefa (data, tarefa, nível, modelo, resultado: ok / refeito / subiu de nível).
- Toda sessão nova lê `docs/STATUS.md` e `MEMORY.md` antes de qualquer coisa.
- `.orchestrator/` não vai para o git e some com o container. Pendência, decisão ou achado de revisão que precise sobreviver vai para o `docs/STATUS.md`.
- Trabalho em andamento ou sem commit no fim da sessão: registre no `docs/STATUS.md` o que falta e o que precisa ser refeito.
- Antes de bater o limite de uso ou encerrar: push de tudo, com `MEMORY.md` e `docs/STATUS.md` em dia.

## Sessão nova

- Rode o instalador do claude-setup se o ambiente for novo (ele é idempotente e instala Codex, yt-dlp, ffmpeg e plugins).
- Codex numa sessão na nuvem: o login vale só para aquele container. Rode `codex login --device-auth` e passe o link e o código para o usuário aprovar. A rede precisa liberar `auth.openai.com`, `api.openai.com` e `chatgpt.com`.

## Regras gerais

- **Segredos** (chaves, tokens, senhas) só num `.env` que está no `.gitignore`. Nunca no chat, em commit, em brief ou em log.
- **Telas novas** passam pela skill `unslop`: no brief e na revisão. Nada com cara de gerado por IA.
- **Nada de emoji na interface:** só ícones em SVG.
- **Sem gastar dinheiro:** prefira soluções grátis. Dependência ou serviço pago só se for realmente necessário, com justificativa.
- **Código novo** começa pela skill `search-first`.
- **Vídeo ou reel:** use a skill `watch` quando disponível; senão, baixe com `yt-dlp`, extraia quadros com `ffmpeg` e leia as imagens.
- **Commit** só depois de revisar. Workers não fazem commit nem push.
- Diga ao usuário qual modelo fez cada parte.
- Antes de comando destrutivo (apagar, `git reset --hard`, force push), explique o que se perde e peça ok.
- Não remova funcionalidade que já existe. Mudanças mínimas e seguras.
- Decisão irreversível ou ambígua: pergunte. O resto: decida e explique em uma linha.
<!-- claude-setup:end -->

# Encore

App de macro para Windows, no estilo do TinyTask: grava e repete mouse e teclado, com perfis salvos.

## Regra do projeto: o orquestrador nunca mexe no código

Reforça a regra principal do bloco acima: o orquestrador não escreve nem edita código em momento nenhum, nem uma linha, nem para corrigir o que um worker deixou errado. Se a revisão achar problema, volta para um worker.
Tarefas independentes vão para vários workers em paralelo, seguindo a seção "Paralelismo".
