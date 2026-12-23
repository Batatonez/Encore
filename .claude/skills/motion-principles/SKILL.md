---
name: motion-principles
description: 19 princípios de UX e animação (exagero, origem, stagger, squash and stretch, rubber banding, Doherty, antecipação, Fitts, ease, Hick, follow-through, arcos, Von Restorff, timing, interrupção, ação secundária, volume, frequência de uso, pico-fim). Use ao criar ou revisar qualquer animação, transição ou microinteração (web, desktop ou mobile), junto com apple-design e unslop.
---

# Motion Principles

Lista escrita a partir de uma lista pública de 19 princípios ("19 Principles of UX & Animation"). Use junto com `apple-design` (como a mola se comporta) e `unslop` (como a tela parece). Se o projeto tiver um documento de direção visual, ele vale por cima desta lista.

## Como usar

- Criando: antes de escrever a animação, diga qual princípio ela serve. Sem princípio, sem animação.
- Auditando: passe pelo "Checklist de auditoria" no fim.
- Ferramentas comuns: na web, CSS `transition` com `cubic-bezier`, Web Animations ou uma mola em JS (amortecimento e tempo de resposta, com estado de posição e velocidade que sobrevive à troca de alvo). No SwiftUI, `.spring(response:dampingFraction:)` / `.smooth` / `.snappy`.

## Conflitos resolvidos (leia primeiro)

- **Timing < 300 ms x molas mais longas** (resposta de 0,3 a 0,4 s). Molas são interrompíveis e mudam de alvo sem salto. O que conta: a resposta inicial começa em menos de 100 ms (o primeiro quadro já se mexe) e o movimento assenta visualmente em até cerca de 400 ms. Nada passa de 2 s. Duração fixa de CSS, sem mola: abaixo de 300 ms.
- **Exagero x Frequência de uso.** Exagerar só em erro, sucesso raro e eventos únicos (primeiro acesso, conclusão de uma tarefa longa, limite atingido). Ação feita dezenas de vezes por dia (abrir um painel, alternar um item, trocar de aba) fica quase seca.
- **Reduzir movimento.** Todo princípio abaixo respeita `prefers-reduced-motion` (e a opção equivalente do app ou do sistema): troca por fade de até 100 ms ou por nada. Sem mola, sem deslocamento, sem overshoot. Estado e feedback continuam existindo, só sem movimento.
- **Nada de glow, blur, loop sem motivo** (ver `unslop`). Animação sem motivo é removida.

## Os 19 princípios

### 1. Exaggeration (exagero)
- O que é: feedback maior que o natural para a mensagem chegar.
- Regra: só para erro ou evento raro. Deslocamento de 6 a 10 px, 3 oscilações, até 350 ms; amplitude cresce com a gravidade.
- Exemplo: senha ou código errado sacode o cartão inteiro, não só o campo.
- Erro comum: sacudir em validação trivial ou em ação frequente.

### 2. Origin awareness (origem)
- O que é: o elemento nasce de onde o toque ou clique aconteceu.
- Regra: `transform-origin` no ponto de origem; a transição parte do retângulo de origem (FLIP).
- Exemplo: um menu abre crescendo a partir do botão que o chamou; uma miniatura viaja até virar a imagem grande.
- Erro comum: tudo aparecendo do centro da tela, com fade genérico.

### 3. Staggering (escalonar)
- O que é: itens de um grupo entram um depois do outro.
- Regra: 20 a 40 ms entre itens, no máximo 6 itens escalonados; o resto entra junto. Total abaixo de 300 ms de atraso acumulado.
- Exemplo: linhas de uma lista, cartões de um painel ao abrir.
- Erro comum: escalonar 20 linhas e a última aparece depois de um segundo.

### 4. Squash and stretch
- O que é: o objeto deforma com a velocidade e o impacto, mantendo o volume.
- Regra: no máximo 6% de deformação (`scaleX`/`scaleY` inversos); só em elementos que têm "massa" (pílula, bolha, cartão).
- Exemplo: uma pílula alonga um pouco ao crescer em largura e relaxa ao assentar.
- Erro comum: deformar texto ou ícone; passar de 10%.

### 5. Rubber banding
- O que é: passou do limite, estica com resistência e volta.
- Regra: resistência crescente (arrasto de 30 a 50% do dedo além do limite), retorno por mola com amortecimento entre 0,8 e 1.
- Exemplo: arrastar uma lista além do fim; puxar uma gaveta além do topo.
- Erro comum: parar seco na borda, ou deixar passar sem resistência.

### 6. Doherty threshold
- O que é: resposta em até 400 ms mantém a pessoa produtiva.
- Regra: feedback visual em menos de 100 ms (estado de pressionado, mola começando); resultado em menos de 400 ms. Se a ação demora mais, mostre progresso real, não espere em silêncio.
- Exemplo: o botão muda na hora e confirma depois que o servidor respondeu; um download mostra a barra de progresso.
- Erro comum: esperar a resposta do servidor para mudar qualquer pixel.

### 7. Anticipation
- O que é: uma pequena preparação contrária antes da ação principal.
- Regra: recuo de 2 a 6 px ou escala de 0,96 por 60 a 90 ms. Só em ações grandes, não em toggles.
- Exemplo: um cartão recua um pouco antes de sair; um botão afunda a 0,94 ao pressionar (90 ms).
- Erro comum: preparar demais e atrasar a resposta (conflita com Doherty: a preparação conta no orçamento de 100 ms).

### 8. Fitts's law
- O que é: alvo grande e perto é mais fácil de acertar.
- Regra: alvo de toque mínimo 44x44 pt; ação principal na zona do polegar; a área de clique pode ser maior que o desenho.
- Exemplo: botões de ícone com área de toque ampliada.
- Erro comum: ícone de 20 px sem área de toque ampliada; ação destrutiva colada à principal.

### 9. Slow in, slow out
- O que é: movimento acelera e desacelera, não anda em velocidade constante.
- Regra: nunca `linear` para movimento (só para progresso e rotação contínua). Mola ou `cubic-bezier(0.2, 0, 0, 1)` para entrar, `cubic-bezier(0.4, 0, 1, 1)` para sair. Saída mais rápida que entrada.
- Exemplo: o que sai usa mola sem overshoot e resposta curta (cerca de 0,16 s); o que entra, um pouco de overshoot e resposta de cerca de 0,36 s.
- Erro comum: `ease-in-out` padrão do navegador em tudo.

### 10. Hick's law
- O que é: mais opções, decisão mais lenta.
- Regra: no máximo 5 a 7 ações visíveis por vez; agrupe o resto. Animação não esconde excesso de opções.
- Exemplo: a tela principal mostra poucas ações e leva o restante para configurações.
- Erro comum: oferecer tudo de uma vez "porque cabe".

### 11. Follow-through
- O que é: partes continuam um instante depois que o corpo parou.
- Regra: atraso de 40 a 80 ms e overshoot pequeno (amortecimento 0,7 a 0,86) em elementos secundários presos ao principal.
- Exemplo: um balão chega com leve overshoot e o rótulo assenta depois.
- Erro comum: tudo para no mesmo quadro, com cara de robô; ou balançar por mais de 500 ms.

### 12. Arcs
- O que é: coisas naturais se movem em curva, não em reta.
- Regra: para deslocamento longo e diagonal, combine eixos com tempos diferentes (x e y com molas distintas) ou use trajetória curva. Deslocamentos curtos (< 24 px) ficam retos.
- Exemplo: um item "indo" para a lixeira; uma imagem voando do canto até o lugar.
- Erro comum: trajetória em linha reta de 300 px, parecendo slide de apresentação.

### 13. Von Restorff
- O que é: o que é diferente se destaca.
- Regra: um único destaque por tela. Se itens têm estado ligado/desligado, o desligado é neutro e igual para todos; o ligado pode ter cor própria.
- Exemplo: o único alerta ativo da tela; o item ligado com sua cor.
- Erro comum: tudo colorido ou tudo pulsando; então nada se destaca.

### 14. Timing
- O que é: duração certa define o peso e a percepção de rapidez.
- Regra: transição de UI com duração fixa entre 120 e 300 ms (micro: 90 a 150; painel: 200 a 300). Mola: ver "Conflitos resolvidos". Reduzir movimento: fade de 100 ms.
- Exemplo: `:active` de um botão com 90 ms; troca de aba com 180 ms.
- Erro comum: 500 ms "para ficar bonito"; mesma duração para tudo.

### 15. Interruptible motion
- O que é: dá para mudar de ideia no meio da animação.
- Regra: usar mola que herda velocidade (mudar o alvo continua da posição e velocidade atuais) ou animações que se fundem (SwiftUI, `UIViewPropertyAnimator`). Nunca bloquear a interface até a animação acabar nem reiniciar do zero.
- Exemplo: passar o mouse e tirar rápido: o elemento inverte sem salto.
- Erro comum: keyframes CSS que recomeçam ou travam cliques durante a animação.

### 16. Secondary action
- O que é: pequeno floreio que reforça a ação principal sem roubar a cena.
- Regra: no máximo um secundário por ação, mais fraco e mais curto que o principal (opacidade, 4 px, 100 a 200 ms).
- Exemplo: ao acionar um botão, o ícone dá um pulso leve e o rótulo confirma; ao concluir um download, a barra vira um check.
- Erro comum: três efeitos competindo; confete em ação banal.

### 17. Solid drawing (volume)
- O que é: profundidade e volume consistentes: luz, sombra e camadas coerentes.
- Regra: uma direção de luz só; elevação por sombra suave e camadas (material translúcido do `apple-design`), não por brilho. Ao animar, sombra e escala acompanham a "altura".
- Exemplo: um painel expandido projeta sombra maior que o compacto; cartão levantado ao arrastar.
- Erro comum: sombras em direções diferentes, glow no lugar de sombra.

### 18. Frequency of use
- O que é: quanto mais usado, menos animação.
- Regra: ação diária (abrir painel, alternar item, trocar aba, atalhos de teclado): máximo 150 ms, sem overshoot. Ação rara (primeiro acesso, erro): pode ter mais personalidade.
- Exemplo: um toggle é quase instantâneo; a tela de boas-vindas ganha um momento de celebração.
- Erro comum: animação linda que cansa na centésima vez.

### 19. Peak-end rule
- O que é: a pessoa lembra do pico e do final da experiência.
- Regra: invista no momento de maior valor e no fim do fluxo: um único detalhe cuidado, curto, com texto claro. O resto fica discreto.
- Exemplo: fim de um download (check e resumo), fim de um cadastro ("Pronto") e retorno limpo ao estado de repouso.
- Erro comum: polir a entrada e deixar o final abrupto ou cheio de pop-ups.

## Checklist de auditoria

Responda sim ou não. Qualquer "não" vira correção ou justificativa.

1. A animação serve a um princípio acima, dito em uma frase?
2. A resposta ao toque ou clique começa em menos de 100 ms?
3. Transição de duração fixa abaixo de 300 ms? Molas assentam visualmente em cerca de 400 ms ou menos?
4. Dá para interromper e reverter sem salto?
5. Nasce da origem do toque e sai para onde o usuário espera?
6. Tem ease (mola ou curva); nada `linear` em movimento?
7. A frequência de uso combina com a intensidade (diário seco, raro expressivo)?
8. Há no máximo um destaque e um floreio secundário?
9. Alvos de toque com pelo menos 44x44?
10. Reduzir movimento troca por fade de até 100 ms ou nada?
11. Sem emoji, glow, blur e loop sem motivo?
12. Funciona em tema claro e escuro e em 60 fps sem travar (apenas `transform` e `opacity`)?

## Como medir

- Tempo de resposta: `performance.now()` no evento de entrada e no primeiro quadro alterado (`requestAnimationFrame`); esperar menos de 100 ms.
- Assentamento: registrar quando a mola fica em repouso; ou comparar `getBoundingClientRect` entre quadros.
- Playwright: dispare o evento, amostre `getComputedStyle` ou o retângulo a cada quadro, confira duração, ausência de salto ao interromper e comportamento com `page.emulateMedia({ reducedMotion: "reduce" })`.
- iOS: Xcode Instruments (Core Animation) e teste de Reduzir Movimento em Ajustes > Acessibilidade > Movimento.
