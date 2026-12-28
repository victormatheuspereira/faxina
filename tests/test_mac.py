"""Testes da versão Mac: abre o app de verdade em um terminal virtual, com uma casa fictícia."""
import fcntl
import os
import plistlib
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "mac", "faxina.py")
H = os.path.realpath(tempfile.mkdtemp(prefix="faxina-"))
S, U, R = "Library/Application Support/", "Library/", "raiz/"
CODES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def make(p, mb=1.0, old=0):
    p = os.path.join(H, p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as out:
        out.write(os.urandom(int(mb * 1048576)))
    if old:
        os.utime(p, (time.time() - old * 86400,) * 2)


def ex(p):
    return os.path.exists(os.path.join(H, p))


def session(args, steps):
    """Aperta cada tecla quando o texto esperado aparece na tela."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.update(FAXINA_HOME=H, COLORTERM="truecolor", TERM="xterm-256color")
        os.environ.pop("COLUMNS", None)
        os.execv(sys.executable, [sys.executable, APP] + args)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 34, 100, 0, 0))
    buffer = b""
    for want, answer in steps:
        end = time.time() + 60
        while True:
            assert time.time() < end, "esperava %r em:\n%s" % (want, last)
            if select.select([fd], [], [], .2)[0]:
                buffer += os.read(fd, 65536)
            last = CODES.sub("", buffer.decode("utf8", "replace").split("\x1b[H")[-1])
            if want in last:
                time.sleep(.15)
                break
        os.write(fd, answer.encode())
    while True:
        try:
            if not os.read(fd, 65536):
                break
        except OSError:
            break
    assert os.waitpid(pid, 0)[1] == 0


def test_clean():
    gone = [U + "Caches/com.teste.app/x", U + "Logs/velho.log", S + "AppX/Code Cache/a", S + "Adobe/Common/Media Cache Files/v.cfa",
            ".npm/_cacache/z", U + "Caches/Adobe/After Effects/27.0/Disk Cache.noindex/d",
            S + "Adobe/Adobe Photoshop 2027/CT Font Cache/f", "tmp/Photoshop Temp123"]
    stay = [U + "Caches/com.apple.Safari/x", S + "AppX/Cookies", S + "AppX/Local Storage/l", "Documents/importante.txt",
            "Documents/Cache/meu.txt", ".npm/_npx/m", U + "Caches/CSXS/s", S + "Adobe/Common/LUTs/l", "tmp/outro",
            S + "Adobe/Adobe Photoshop 2027/AutoRecover/meu.psb", "Movies/P/Adobe Premiere Pro Auto-Save/p.prproj"]
    for p in gone:
        make(p, 1, 30)
    for p in stay:
        make(p, .1, 30)
    make(U + "Logs/novo.log")
    make("Downloads/novo.dmg")
    make("Downloads/velho.dmg", 1, 60)
    make("Movies/P/Adobe Premiere Pro Video Previews/r.mov")
    os.symlink(H + "/Documents", os.path.join(H, U, "Caches/com.link.mau"))
    os.symlink(H + "/Documents", os.path.join(H, S, "AppX/Cache"))
    steps = [("Q sair", "1"), ("Q voltar", "t"), ("◉ Adobe: prévias", "\r"), ("não, voltar", "s"), ("Prontinho", "x"), ("Q sair", "q")]
    session(["--simular"], steps)
    assert all(map(ex, gone + stay))
    session([], steps)
    assert not [p for p in gone if ex(p)], [p for p in gone if ex(p)]
    assert all(map(ex, stay + [U + "Logs/novo.log", "Downloads/novo.dmg"]))
    assert not ex("Downloads/velho.dmg") and len(os.listdir(H + "/.Trash")) == 2


def test_uninstall():
    def app(path, bid, name, version="1.0"):
        make(path + "/Contents/MacOS/x", 1)
        with open(os.path.join(H, path, "Contents/Info.plist"), "wb") as out:
            plistlib.dump({"CFBundleIdentifier": bid, "CFBundleName": name, "CFBundleShortVersionString": version}, out)

    app(R + "Applications/Foto Legal.app", "com.acme.foto", "Foto")
    app(R + "Applications/Foto Pro.app", "com.acme.foto.pro", "Foto Pro")
    for year in ("2026", "2027"):
        app(R + "Applications/Adobe Teste %s/Adobe Teste %s.app" % (year, year), "com.adobe.Teste", "Teste", year[2:] + ".1")
    mine = [S + "Foto Legal/d", S + "acme/foto/d", U + "Caches/com.acme.foto/c", U + "Preferences/com.acme.foto.plist",
            U + "Containers/com.acme.foto.helper/x", U + "Group Containers/T123.com.acme.foto/x",
            U + "LaunchAgents/com.acme.foto.agent.plist", R + "Library/LaunchDaemons/com.acme.foto.daemon.plist",
            R + "Users/Shared/Foto Legal/x"]
    adobe = [S + "Adobe/Adobe Teste 2026/p", U + "Preferences/Adobe Teste 2026 Settings/p", U + "Preferences/Adobe/Teste/26.0/p"]
    others = [S + "Foto Pro/d", U + "Preferences/com.acme.foto.pro.plist", U + "Containers/com.acme.foto.pro.helper/x",
              S + "acme/outro/d", S + "Foto Legal 2/d", U + "Preferences/com.acme.fotografia.plist", "Documents/Foto Legal/meu.txt",
              S + "Adobe/Adobe Teste 2027/p", U + "Preferences/Adobe/Teste/27.0/p", U + "Preferences/com.adobe.Teste.plist"]
    for p in mine + adobe + others:
        make(p, .2)

    def go(name, answer, args=()):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, %r); import faxina as f; "
                "print([a['name'] for a in f.heavy_apps()].index(%r))" % (os.path.dirname(APP), name))
        down = int(subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, env=dict(os.environ, FAXINA_HOME=H)).stdout)
        session(list(args), [("Q sair", "2")] + [("Enter apagar app", "\x1b[B")] * down
                + [("Enter apagar app", "\r"), ("Enter apagar   Q", "\r"), ("não, voltar", answer)]
                + ([("Prontinho", "x")] if answer == "s" else [("Enter apagar   Q", "q")]) + [("Enter apagar app", "q"), ("Q sair", "q")])

    go("Foto Legal", "s", ["--simular"])
    go("Foto Legal", "n")
    assert all(map(ex, mine + adobe + others))
    go("Foto Legal", "s")
    assert not [p for p in mine if ex(p)] and not ex(R + "Applications/Foto Legal.app") and all(map(ex, others + adobe))
    go("Adobe Teste 2026", "s")
    assert not [p for p in adobe if ex(p)] and not ex(R + "Applications/Adobe Teste 2026") and all(map(ex, others))


def test_trash():
    make(".Trash/video.mov")
    os.symlink(H + "/Documents", H + "/.Trash/atalho")
    session([], [("Q sair", "9"), ("não, voltar", "n"), ("Q sair", "q")])
    assert ex(".Trash/video.mov")
    session([], [("Q sair", "9"), ("não, voltar", "s"), ("Prontinho", "x"), ("Q sair", "9"), ("já está vazia", "x"), ("Q sair", "q")])
    assert not os.listdir(H + "/.Trash") and ex("Documents/importante.txt")


if __name__ == "__main__":
    try:
        for test in (test_clean, test_uninstall, test_trash):
            test()
            print("ok", test.__name__, flush=True)
    finally:
        shutil.rmtree(H, ignore_errors=True)
