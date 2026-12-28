"""Monta o texto do release: python3 ferramentas/notas.py VERSAO USUARIO/REPO COMMIT

Usa notas/VERSAO.md quando existe. Sem esse arquivo, lista os commits desde a versão anterior.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
version, repo, commit = sys.argv[1:4]
raw = "https://raw.githubusercontent.com/%s/%s/docs/prints" % (repo, commit)


def git(*args):
    return subprocess.run(["git"] + list(args), cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode("utf-8").strip()


own = os.path.join(ROOT, "notas", version + ".md")
if os.path.exists(own):
    with open(own, encoding="utf-8") as f:
        body = f.read().strip()
else:
    tags = [t for t in git("tag", "--list", "v*", "--sort=-v:refname").splitlines() if t != "v" + version]
    subjects = git("log", "--no-merges", "--format=%s", (tags[0] + ".." if tags else "") + commit).splitlines()
    items = [s for s in dict.fromkeys(subjects) if not re.match(r"Versão \d", s)]
    body = "## O que mudou\n\n" + "\n".join("- " + s for s in items or ["Ajustes internos."])
    body += "\n\n## Como está o programa\n\n| Mac | Windows |\n| --- | --- |\n| ![Mac]({PRINTS}/mac-menu.png) | ![Windows]({PRINTS}/win-menu.png) |"
    if tags:
        body += "\n\n[Ver todas as mudanças no código](https://github.com/{REPO}/compare/%s...v{VERSAO})" % tags[0]

body += """

## Baixar

**Mac:** baixe **Faxina-Mac-{VERSAO}.zip**, descompacte e abra `Abrir no Mac.command`.
Se o macOS bloquear, vá em Ajustes > Privacidade e Segurança e clique em **Abrir Mesmo Assim**.
Na primeira vez ele pode pedir para instalar as ferramentas da Apple, que trazem o Python.

**Windows 10 e 11:** baixe **FaxinaWin-{VERSAO}.exe** e abra. Não precisa instalar nada.
O programa não tem assinatura digital, então o SmartScreen pode avisar: **Mais informações > Executar assim mesmo**.

> Caches e temporários são apagados de vez. Na primeira vez, abra pelo terminal com `--simular`, que não apaga nada.
"""
for key, value in (("{PRINTS}", raw), ("{VERSAO}", version), ("{REPO}", repo)):
    body = body.replace(key, value)
sys.stdout.buffer.write(body.encode("utf-8"))
