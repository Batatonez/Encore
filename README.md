# Encore

O Encore grava ações do mouse e do teclado e repete a macro no Windows.

## Recursos

- Gravar e repetir ações, com perfis e atalho próprio para cada perfil.
- Em **Editar ações**, ver o que o macro faz, apagar uma ação e mudar o tempo de uma espera.
- Ajustar a velocidade de 0,5x a 10x.
- Repetir por quantidade, por tempo ou sem parar.
- Em **Ao iniciar**, escolha outro perfil para rodar uma vez antes da repetição.
- Em **Nova sequência**, toque vários perfis em ordem, cada um quantas vezes quiser. Por exemplo: "Farm" 10 vezes, depois "Vender" 1 vez, e repetir tudo.
- Parada de emergência e contagem antes de gravar.
- Exportar e importar perfis. Sequências não são exportadas, porque dependem dos outros perfis.

Atalhos padrão: **F8** grava, **F9** repete e **F10** para tudo.

## Baixar

Abra a aba **Actions** do repositório (é preciso estar logado no GitHub), selecione uma execução concluída e baixe o artifact **Encore** em `.zip`. Ele contém `Encore 1.0.exe`.

## Rodar do código

No PowerShell, na pasta do projeto:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m encore
```

Para gerar o executável:

```powershell
pyinstaller encore.spec
```

O arquivo será criado em `dist\Encore 1.0.exe`.

## Limitações

- As coordenadas são da tela, não da janela.
- Um programa aberto como administrador só recebe as entradas se o Encore também estiver como administrador.
- Jogos que prendem o mouse, como ao controlar a câmera do Minecraft, não repetem o movimento do mouse.
- O uso de macros pode violar regras de jogos, e anti-cheat pode banir a conta.
- Antivírus pode indicar falso positivo no executável.
- O Encore grava tudo que for digitado. Não grave senhas.
