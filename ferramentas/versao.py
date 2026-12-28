"""Cuida do número da versão, que fica dentro dos dois programas.

  python3 ferramentas/versao.py            mostra a versão atual
  python3 ferramentas/versao.py 1.2.0      muda para 1.2.0
  python3 ferramentas/versao.py --proxima  se a versão atual já foi publicada, soma 1 no último número
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = [os.path.join(ROOT, "mac", "faxina.py"), os.path.join(ROOT, "windows", "faxina_win.py")]
LINE = re.compile(r'^VERSION = "(\d+)\.(\d+)\.(\d+)"$', re.M)


def current():
    found = set()
    for path in FILES:
        with open(path, encoding="utf-8") as f:
            found.add(tuple(map(int, LINE.search(f.read()).groups())))
    assert len(found) == 1, "as versões do Mac e do Windows estão diferentes: %s" % found
    return found.pop()


def write(version):
    for path in FILES:
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(LINE.sub('VERSION = "%d.%d.%d"' % version, text))


def published():
    out = subprocess.run(["git", "tag", "--list", "v*"], cwd=ROOT, stdout=subprocess.PIPE, check=True).stdout.decode()
    return [tuple(map(int, m)) for m in re.findall(r"^v(\d+)\.(\d+)\.(\d+)$", out, re.M)]


if __name__ == "__main__":
    version = current()
    if "--proxima" in sys.argv:
        last = max(published(), default=(0, 0, 0))
        if version <= last:
            version = (last[0], last[1], last[2] + 1)
            write(version)
    elif len(sys.argv) > 1:
        version = tuple(map(int, re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", sys.argv[1]).groups()))
        write(version)
    print("%d.%d.%d" % version)
