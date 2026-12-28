# Faxina

[![Versão](https://img.shields.io/github/v/release/victormatheuspereira/faxina?label=vers%C3%A3o)](https://github.com/victormatheuspereira/faxina/releases/latest)
[![Release](https://github.com/victormatheuspereira/faxina/actions/workflows/release.yml/badge.svg)](https://github.com/victormatheuspereira/faxina/actions/workflows/release.yml)

Limpeza e otimização do computador direto no terminal, com menu, cores e barra de progresso ao vivo.
São dois programas separados: um para **Mac** e outro para **Windows 10 e 11**.

![Menu da Faxina Mac](docs/prints/mac-menu.png)

## Baixar

Na página da **[versão mais recente](https://github.com/victormatheuspereira/faxina/releases/latest)**:

| Sistema | Arquivo | Como abrir |
| --- | --- | --- |
| Mac | `Faxina-Mac-X.Y.Z.zip` | Descompacte e abra `Abrir no Mac.command` |
| Windows | `FaxinaWin-X.Y.Z.exe` | Abra direto, sem instalar nada |

Os programas não têm assinatura digital, então o sistema pode avisar na primeira vez:

- **Mac:** Ajustes > Privacidade e Segurança > **Abrir Mesmo Assim**. O Mac pode pedir para instalar as ferramentas da Apple, que trazem o Python.
- **Windows:** **Mais informações > Executar assim mesmo**.

Pelo código, com Python 3.9 ou mais novo:

```bash
python3 mac/faxina.py
python windows\faxina_win.py
```

Opções das duas versões: `--simular` (não apaga nada), `--relatorio` (só mostra um resumo) e `--versao`.

## Como é

| Escolher o que limpar | Acompanhar a limpeza |
| --- | --- |
| ![Limpeza](docs/prints/mac-limpeza.png) | ![Progresso](docs/prints/mac-progresso.png) |
| **Ver os apps mais pesados** | **Apagar um app por completo** |
| ![Apps](docs/prints/mac-apps.png) | ![Apagar app](docs/prints/mac-apagar.png) |

<details>
<summary>Ver a versão Windows</summary>

| Menu | Limpeza |
| --- | --- |
| ![Menu](docs/prints/win-menu.png) | ![Limpeza](docs/prints/win-limpeza.png) |
| ![Programas](docs/prints/win-apps.png) | ![Apagar programa](docs/prints/win-apagar.png) |

</details>

*Telas reais do programa, com dados fictícios.*

## O que faz

1. **Limpeza:** caches de apps e navegadores, temporários, logs, caches da Adobe e de programação.
2. **Apps mais pesados:** mostra quem ocupa mais e apaga o app com as pastas dele.
3. **Uso da memória:** quem mais usa RAM, com opção de fechar.
4. **Memória:** libera o cache (Mac) ou reduz a memória dos programas (Windows). O efeito é temporário.
5. **Arquivos grandes:** tudo acima de 200 MB nas suas pastas.
6. **Raio-X das pastas:** navegue e veja onde está o espaço.
7. **Início automático:** o que abre junto com o computador.
8. **Histórico:** o que a Faxina já fez.
9. **Esvaziar Lixeira.**

## Segurança

- Nada é apagado sem confirmação na tela.
- Caches e temporários são apagados de vez. Arquivos seus e sobras de apps vão para a Lixeira.
- Caches de apps abertos ficam de fora, assim como senhas, cookies, documentos e projetos.
- Ao apagar um app, a tela lista tudo antes. No CapCut, isso inclui a pasta de projetos, com um aviso em vermelho.

## Por dentro

```mermaid
flowchart LR
  A[Procurar] --> B[Medir em paralelo] --> C[Você escolhe] --> D[Você confirma]
  D --> E[Conferir de novo<br>apps abertos] --> F{Caminho<br>permitido?}
  F -- não --> G[Ignorar]
  F -- cache --> H[Apagar]
  F -- app ou arquivo seu --> I[Lixeira]
```

- **Python puro**, sem dependências, com cada versão em um único arquivo.
- **Trava de caminhos:** a função `allowed` confere o caminho real contra as pastas permitidas. Links simbólicos e junções nunca são seguidos.
- **Apps no Mac:** as sobras são achadas pelo identificador (`com.empresa.app`) ou pelo nome exato. O que outro app também usa fica.
- **Programas no Windows:** o Registro só é lido. Primeiro abre o desinstalador oficial, e só depois as sobras vão para a Lixeira. Apps da Microsoft Store não aparecem.

## Versões e testes

Cada atualização em `mac/` ou `windows/` enviada para a `main` roda os testes no GitHub.
Se os do Windows passarem, sai um release novo com os arquivos prontos. Os do Mac rodam em paralelo; rode-os também antes de enviar.

- O último número sobe sozinho: 1.0.0, 1.0.1, 1.0.2…
- Para uma mudança maior, use `python3 ferramentas/versao.py 1.1.0` antes de enviar.
- Para um texto caprichado, crie `notas/1.1.0.md`. Sem ele, o release lista os commits.
- Se o visual mudar, `python3 ferramentas/prints.py` refaz os prints.

Para testar no seu computador, com pastas fictícias:

```bash
python3 tests/test_mac.py
python3 tests/test_windows.py
```
