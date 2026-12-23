---
name: claude-setup
description: Instala no projeto atual o sistema de trabalho do claude-setup - sessão principal como orquestrador que delega para workers Claude (haiku, sonnet, opus) e OpenAI via Codex, regras anti-overengineering, memória entre sessões (MEMORY.md e docs/STATUS.md), log de delegação, skills e plugins fixados por SHA. Use quando o usuário chamar /claude-setup ou pedir para instalar o claude-setup.
---

# claude-setup

Você vai instalar o sistema de trabalho do claude-setup no projeto aberto (a raiz do repositório git atual). Siga os passos na ordem. Não apague nada que o projeto já tem.

## Onde estão os arquivos

- Instalado como plugin: a raiz do claude-setup fica dois níveis acima da pasta desta skill (`<pasta desta skill>/../..`), com `templates/`, `skills/`, `install.sh` e `install.ps1`.
- Se essa pasta não tiver `templates/` (por exemplo, a skill está em `.claude/skills/` ou o usuário só mandou o link), clone numa pasta temporária fora do projeto: `git clone --depth 1 https://github.com/Batatonez/claude-setup <pasta-temporária>`.

Chame essa pasta de `SETUP` abaixo.

## Passo 1 (PRIMEIRA coisa): regras no topo do CLAUDE.md

Assim que o usuário mandar /claude-setup, antes de qualquer outra ação, coloque o conteúdo de `SETUP/templates/CLAUDE-block.md` **no topo** do `CLAUDE.md` da raiz do projeto:
- Se o `CLAUDE.md` não existe, crie com o bloco.
- Se existe e não tem `<!-- claude-setup:start -->`, insira o bloco no topo, uma linha em branco, e o conteúdo antigo inteiro embaixo.
- Se já tem os marcadores, troque só o trecho entre `<!-- claude-setup:start -->` e `<!-- claude-setup:end -->` (inclusive) pelo bloco novo. Nunca duplique o bloco.

Depois de inserir o bloco:
- **Adote as regras agora, nesta sessão:** a partir deste ponto você é o orquestrador; não espere sessão nova para isso.
- **Procure conflitos:** leia o CLAUDE.md antigo (abaixo do bloco), `.claude/CLAUDE.md`, `CLAUDE.local.md` e CLAUDE.md de subpastas, se existirem. Liste ao usuário as linhas que contradizem o bloco (ex.: mandam o agente principal escrever código, proíbem subagentes, outro idioma, outro fluxo de commit). Pergunte se quer remover ou ajustar essas linhas. Não apague sem ok. Se o usuário tiver `~/.claude/CLAUDE.md` com regra conflitante, só avise (é fora do repo).
- Se o CLAUDE.md antigo estiver em `.claude/CLAUDE.md` e não houver CLAUDE.md na raiz, o bloco vai no CLAUDE.md da raiz mesmo; avise que os dois são carregados.

O bloco traz: o orquestrador, Fable e `best` proibidos, modelos e roteamento, anti-overengineering, formato do brief, como chamar o Codex, MEMORY.md e STATUS.md, workers e as regras gerais. A partir daqui, você segue essas regras.

## Passo 2: o resto da instalação

Na **raiz do repositório do projeto atual** (nunca num projeto de teste), rode o instalador (ele é idempotente e refaz o Passo 1 do mesmo jeito, sem duplicar):
- Linux, macOS, Git Bash: `bash SETUP/install.sh`
- Windows (PowerShell): `powershell -ExecutionPolicy Bypass -File SETUP\install.ps1`

Ele faz:
- `AGENTS.md` com a seção do worker (mesmo esquema de marcadores, no topo);
- `.claude/agents/worker-haiku.md`, `worker-sonnet.md`, `worker-opus.md`;
- `.claude/skills/` com claude-setup (esta skill, para chamar `/claude-setup` em qualquer sessão nova, inclusive na nuvem), unslop, apple-design, search-first, xtool e motion-principles;
- mescla de `.claude/settings.json` (acrescenta `availableModels` sem Fable, marketplaces fixados por SHA e `enabledPlugins`, sem apagar chaves existentes);
- `MEMORY.md`, `docs/STATUS.md` e `docs/DELEGATION_LOG.md` a partir dos templates, só se não existirem;
- `.gitignore` com `.orchestrator/` e `.env`;
- Codex (`npm i -g @openai/codex`) se faltar;
- yt-dlp e ffmpeg (pule com `--no-media` / `-NoMedia`);
- marketplaces e plugins pela CLI `claude plugin` (pule com `--no-plugins` / `-NoPlugins`).

Arquivos que já existem não são sobrescritos; `--force` / `-Force` sobrescreve só agentes e skills, nunca a memória.

Se não der para rodar o instalador, faça o mesmo à mão, copiando de `SETUP/templates/` e `SETUP/skills/`.

## Passo 3: Passo 0 do sistema

1. `git status`. Se não for repositório, avise o usuário antes de rodar `git init`.
2. `codex --version`. Se faltar: `npm i -g @openai/codex`. Se não estiver logado (`codex login status`): local, `codex login`; na nuvem, `codex login --device-auth` e passe o link e o código para o usuário aprovar. Na nuvem, a rede precisa liberar `auth.openai.com`, `api.openai.com` e `chatgpt.com`. Nunca pule o Codex em silêncio: se não der, avise e siga só com workers Claude.
3. Teste os modelos OpenAI, um por vez:
   - `codex exec --ephemeral -m gpt-6-luna "Responda apenas: OK"`
   - `codex exec --ephemeral -m gpt-6.2-sol "Responda apenas: OK"`
   - `codex exec --ephemeral -m gpt-6.3-astra "Responda apenas: OK"`

   Anote quais funcionam na seção "Ambiente" do `docs/DELEGATION_LOG.md`.
4. Peça ao usuário para abrir `/model` e confirmar que o Fable não aparece.
5. Escreva a primeira entrada do `MEMORY.md` (data e "claude-setup instalado") e atualize o `docs/STATUS.md`.
6. Mostre ao usuário o `git diff` e explique o que foi instalado.
7. Faça commit e push dos arquivos gerados na branch de trabalho (se o usuário pediu para instalar, isso já está autorizado; senão, pergunte antes).

## Passo 4: avisar o usuário (obrigatório, explícito)

Diga ao usuário, com estas palavras ou equivalentes:

1. **Skills e plugins só aparecem numa SESSÃO NOVA.** A lista é carregada só no início da sessão; esta sessão não os mostra e isso é normal. Ele deve fechar e abrir outra no mesmo repositório e branch. O mesmo vale para as regras do CLAUDE.md: só são recarregadas numa sessão nova (por isso o Passo 1 manda adotar já).
2. **Na nuvem (claude.ai/code)**, cada sessão é um container novo e plugin instalado pela CLI some. Só persiste o que está commitado (as 6 skills de `.claude/skills/`, agentes, settings) e o que está adicionado na conta. Entregue a lista exata dos marketplaces para ele adicionar **uma vez por conta** em claude.ai/customize/plugins, no formato `owner/repo`, lida de `extraKnownMarketplaces` em `.claude/settings.json` (campo `source.repo` de cada um). Sem isso, os 7 plugins não aparecem nas sessões na nuvem; as 6 skills locais aparecem mesmo assim.

## Anti-overengineering

Vale para esta instalação e para todo o trabalho depois dela:
- A solução mais simples que resolve o pedido.
- Nenhuma abstração, camada, config, flag, dependência ou arquivo "para o futuro".
- Não generalizar o que tem um uso só.
- Nenhuma feature que não foi pedida.
- Mudar poucas linhas em vez de reescrever.
- Não tratar caso impossível.
- Brief do tamanho da tarefa.
- Não subir de modelo ou nível sem necessidade.

Na instalação, isso quer dizer: não invente arquivos, regras ou configurações além das que estão em `SETUP/templates/`.

## Segurança

- Nenhum segredo no chat, em arquivo versionado ou em commit. Chaves vão para um `.env` que está no `.gitignore`.
- Não mude os SHAs dos marketplaces no `settings.json` sem ler o código do commit novo.
