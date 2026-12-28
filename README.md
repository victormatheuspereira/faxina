# Faxina

Limpeza e otimização do computador direto no terminal, com menu, cores e barra de progresso.
São dois programas separados, cada um em um único arquivo e sem dependências:

| Sistema | Arquivo | Precisa de |
|---|---|---|
| macOS | [`mac/faxina.py`](mac/faxina.py) | Python 3.9 ou mais novo (vem com as ferramentas de linha de comando da Apple) |
| Windows 10 e 11 | [`windows/faxina_win.py`](windows/faxina_win.py) | Nada com o `.exe`, ou Python 3.9 ou mais novo |

![Progresso](docs/progresso.png)
![Apagar um app](docs/apagar-app.png)

*Imagens da versão Mac, com dados fictícios.*

## Como abrir

**Mac**

```bash
python3 mac/faxina.py
```

**Windows com o `.exe`:** na aba **Actions**, abra a última execução verde de *Windows*, baixe **FaxinaWin** e
abra o `FaxinaWin.exe`. Ele não tem assinatura digital, então o SmartScreen pode mostrar um aviso.

**Windows com Python**

```bash
python windows\faxina_win.py
```

Também dá para clicar duas vezes em `windows\Faxina.bat`.

As duas versões aceitam `--simular` (não apaga nada) e `--relatorio` (só mostra um resumo).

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
- A remoção de apps só pega pastas com o nome ou o identificador exato. O que outro app também usa fica.
- **No Mac**, o app vai inteiro para a Lixeira.
- **No Windows**, primeiro abre o desinstalador oficial, e só depois as sobras vão para a Lixeira.
  O Registro só é lido. Apps da Microsoft Store não aparecem na lista.

## Testes

```bash
python3 tests/test_mac.py
python3 tests/test_windows.py
```

Eles usam pastas fictícias. O GitHub Actions também testa a versão Windows em um Windows real e gera o `.exe`.
