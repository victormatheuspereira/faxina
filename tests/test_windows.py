"""Testes da versão Windows em uma casa fictícia. Rodam também no Mac e no Linux.

No Windows, com CI=true, testam ainda a Lixeira, o Registro e um desinstalador de mentira.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = "--real" in sys.argv
if not REAL:
    os.environ["FAXINA_HOME"] = tempfile.mkdtemp(prefix="faxina-")
sys.path.insert(0, os.path.join(ROOT, "windows"))
sys.dont_write_bytecode = True
import faxina_win as f  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
H = f.HOME
A, L = "AppData/Roaming/", "AppData/Local/"


def path(p):
    return os.path.join(H, *p.split("/"))


def make(p, kb=300, old=0):
    os.makedirs(os.path.dirname(path(p)), exist_ok=True)
    with open(path(p), "wb") as out:
        out.write(b"x" * kb * 1024)
    if old:
        os.utime(path(p), (time.time() - old * f.DAY,) * 2)


def link(target, name):
    """Junção no Windows, link simbólico nos outros sistemas."""
    if f.WINDOWS:
        subprocess.run(["cmd", "/c", "mklink", "/J", path(name), path(target)], check=True, stdout=subprocess.DEVNULL)
    else:
        os.symlink(path(target), path(name))


def ex(p):
    return os.path.exists(path(p))


def play(screen, steps):
    """Abre uma tela e aperta as teclas quando o texto esperado aparece."""
    frames, steps, idle = [], list(steps), [0]

    def draw(lines):
        frames.append(f.ANSI.sub("", "\n".join(lines)))

    def key(timeout=None):
        if steps and steps[0][0] in frames[-1]:
            idle[0] = 0
            return steps.pop(0)[1]
        idle[0] += 1
        assert timeout is not None and idle[0] < 5, "esperava %r em:\n%s" % (steps[:1], frames[-1])
        return None

    f.draw, f.key, f.flush_keys, f.INTERACTIVE = draw, key, lambda: None, True
    screen()
    assert not steps, "sobraram teclas: %r" % steps
    return frames


def test_clean():
    f.running_names = lambda: {"explorer", "discord"}
    # no Windows a data de criação de um arquivo novo é agora: olha só a de modificação
    f.old_files.__globals__["WINDOWS"] = False
    gone = [L + "Temp/velho/a.tmp", L + "Google/Chrome/User Data/Default/Cache/c", L + "Google/Chrome/User Data/Profile 1/Code Cache/c",
            L + "Mozilla/Firefox/Profiles/x.default/cache2/c", A + "AppX/GPUCache/g", A + "Adobe/Common/Media Cache Files/v.cfa",
            A + "Adobe/Adobe Photoshop 2026/CT Font Cache/f", L + "Temp/Photoshop Temp123", L + "D3DSCache/s", L + "npm-cache/_cacache/n",
            L + "CrashDumps/d.dmp", "Windows/Temp/w.tmp"]
    stay = [L + "Temp/novo.tmp", L + "Google/Chrome/User Data/Default/Login Data", L + "Google/Chrome/User Data/Default/Network/Cookies",
            A + "AppX/Local Storage/l", A + "discord/Cache/aberto", A + "Adobe/Common/LUTs/l", "Documents/importante.txt",
            A + "Adobe/Adobe Photoshop 2026/AutoRecover/p.psb", "Videos/P/Adobe Premiere Pro Auto-Save/p.prproj", "Downloads/novo-setup.exe",
            "Downloads/portatil.exe"]
    for p in gone:
        make(p, old=30)
    for p in stay:
        make(p, 10, 0 if "novo" in p else 60)
    make("Downloads/velho-setup.exe", old=60)
    make("Videos/P/Adobe Premiere Pro Video Previews/r.mov", old=60)
    make("somente-leitura", old=30)
    shutil.move(path("somente-leitura"), path(L + "D3DSCache/leitura"))
    os.chmod(path(L + "D3DSCache/leitura"), 0o444)
    link("Documents", L + "Temp/atalho")
    link("Documents", L + "D3DSCache/atalho")
    link("Documents", A + "AppX/Cache")
    steps = [("Q voltar", "t"), ("● Adobe: prévias", "enter"), ("sim, pode", "s"), ("Prontinho", "x")]
    f.SIMULATE = True
    play(f.screen_clean, steps)
    assert all(map(ex, gone + stay))
    f.SIMULATE = False
    frames = play(f.screen_clean, steps)
    assert any("Faxina em andamento" in x and "100%" in x for x in frames)
    assert not [p for p in gone if ex(p)], [p for p in gone if ex(p)]
    assert all(map(ex, stay)), [p for p in stay if not ex(p)]
    assert not ex("Downloads/velho-setup.exe") and not ex("Videos/P/Adobe Premiere Pro Video Previews")
    assert len(os.listdir(path("Lixeira"))) == 2
    for bad in ("Documents/importante.txt", A + "AppX/Local Storage", L + "Google/Chrome/User Data", A + "Adobe", ""):
        assert not f.allowed(path(bad)), bad
    f.old_files.__globals__["WINDOWS"] = os.name == "nt"


def test_apps():
    def entry(name, folder, version="1.0", publisher="Acme Ltda", exe="x"):
        make("PF/%s/%s.exe" % (folder, exe), 500)
        values = {"DisplayName": name, "UninstallString": "u.exe", "InstallLocation": path("PF/" + folder), "Publisher": publisher,
                  "DisplayVersion": version, "DisplayIcon": path("PF/%s/%s.exe" % (folder, exe)) + ",0", "on": True}
        values["check"] = lambda: values["on"]
        return values

    listed = [entry("Foto Legal 1.2.3 (x64)", "Foto Legal", exe="fotolegal"), entry("Foto Pro", "Foto Pro"),
              entry("Adobe Premiere Pro 2026", "Adobe Premiere Pro 2026", "26.1", "Adobe Inc."),
              entry("Adobe Premiere Pro 2027", "Adobe Premiere Pro 2027", "27.0", "Adobe Inc."),
              {"DisplayName": "Visual C++ Redistributable", "UninstallString": "u"}, {"DisplayName": "Sem desinstalador"}]
    f.registry_apps = lambda: [v for v in listed if v.get("on", True)]
    mine = [A + "Foto Legal/d", L + "fotolegal/d", A + "Acme/Foto Legal/d", "ProgramData/Foto Legal/d",
            A + "Microsoft/Windows/Start Menu/Programs/Foto Legal.lnk", "Desktop/Foto Legal.lnk"]
    others = [A + "Foto Pro/d", A + "Acme/outro/d", A + "Foto Legal 2/d", "Documents/Foto Legal/meu.txt", "Desktop/Foto Legal.txt",
              A + "Adobe/Premiere Pro/27.0/p", A + "Adobe/Common/x", "PF/Foto Pro/x.exe"]
    old = [A + "Adobe/Premiere Pro/26.0/p"]
    for p in mine + others + old:
        make(p, 50)

    def go(name, answer, simulate=False):
        f.SIMULATE = simulate
        apps = f.heavy_apps()
        assert len(apps) == sum(v.get("on", False) for v in listed)
        row = next(v for v in listed if v["DisplayName"] == name)
        app = next(a for a in apps if a["name"] == name)

        def uninstall():
            row["on"] = False
            os.unlink(os.path.join(app["folder"], os.listdir(app["folder"])[0]))
        orig = f.heavy_apps

        def patched():
            out = orig()
            next(a for a in out if a["name"] == name)["uninstall"] = uninstall
            return out
        f.heavy_apps = patched
        down = [a["name"] for a in apps].index(name)
        play(f.screen_apps, [("mais ocupam", "down")] * down + [("mais ocupam", "enter"), ("Encontrei", "enter"), ("não, voltar", answer)]
             + ([("Prontinho", "x")] if answer == "s" else [("Encontrei", "q")]) + [("mais ocupam", "q")])
        f.heavy_apps, f.SIMULATE = orig, False

    legal = "Foto Legal 1.2.3 (x64)"
    go(legal, "s", simulate=True)
    go(legal, "n")
    assert all(map(ex, mine + others + old))
    go(legal, "s")
    assert not [p for p in mine if ex(p)], [p for p in mine if ex(p)]
    assert not ex("PF/Foto Legal") and all(map(ex, others + old))
    go("Adobe Premiere Pro 2026", "s")
    assert not ex(old[0]) and not ex("PF/Adobe Premiere Pro 2026") and all(map(ex, others))


def test_guards():
    for bad in ("", ".", "Documents", "Desktop", "AppData/Roaming", "AppData", "Windows", "Windows/System32", "ProgramData"):
        os.makedirs(path(bad), exist_ok=True)
        assert f.safe_folder(path(bad)) == "", bad
    assert f.safe_folder(os.path.abspath(os.sep)) == ""
    cases = {'"C:\\A B\\un.exe" /S x': ("C:\\A B\\un.exe", "/S x"), "C:\\A B\\un.exe /S": ("C:\\A B\\un.exe", "/S"),
             "MsiExec.exe /I{AB-1}": ("MsiExec.exe", "/X{AB-1}"), "C:\\un.exe": ("C:\\un.exe", "")}
    for command, expected in cases.items():
        assert f.split_command(command) == expected, f.split_command(command)


def test_other_screens():
    make("Videos/grande.mov", 210 * 1024)
    os.makedirs(path("AppData/x"), exist_ok=True)
    frames = play(f.screen_files, [("grande.mov", " "), ("●", "enter"), ("não, voltar", "s"), ("Prontinho", "x")])
    assert not ex("Videos/grande.mov") and frames
    play(f.screen_folders, [("Raio-X", "q")])
    play(f.screen_history, [("Limpeza", "x")])
    play(f.screen_startup, [("Início", "x")])
    play(f.screen_trash, [("sem volta" if False else "Não tem volta", "n")])
    assert f.trash_info()[1]
    play(f.screen_trash, [("Não tem volta", "s"), ("Lixeira vazia", "x")])
    assert not f.trash_info()[1] and ex("Documents/importante.txt")
    play(f.screen_trash, [("já está vazia", "x")])
    play(f.home, [("Seu PC agora", "down"), ("► 2", "9"), ("já está vazia", "x"), ("Seu PC agora", "q")])


def test_widths():
    original = f.shutil.get_terminal_size
    for n in (48, 80, 100, 140):
        f.shutil.get_terminal_size = lambda d=None, n=n: os.terminal_size((n, 34))
        app = {"name": "Nome bem comprido de programa 2027", "app": 5e9, "data": 2e10}
        lines = f.panel() + f.box("Título comprido demais para uma janela estreita (1 de 40)", [f.app_row(app, 3e10)])
        assert {f.width(x) for x in lines} == {f.cols() - 2}
    f.shutil.get_terminal_size = original


def test_real_windows():
    """Só no Windows do GitHub: usa a Lixeira, o Registro e processos de verdade."""
    import winreg
    assert len(f.processes()) > 10 and f.memory()["used"] > 1e8 and f.heavy_memory()[0]["rss"] > 1e6
    assert any(p[0] == os.getpid() and p[2] > 1e6 for p in f.processes())
    print("  programas no Registro:", len(f.installed_apps()))
    folder = tempfile.mkdtemp(prefix="Faxina Teste ")
    item = os.path.join(folder, "vai para a lixeira ção.txt")
    with open(item, "w") as out:
        out.write("x" * 5000)
    before = f.trash_info()
    assert f.to_trash(item) and f.trash_info()[1] == before[1] + 1, (before, f.trash_info())
    f.empty_trash()
    assert f.trash_info()[1] == 0
    # desinstalador de mentira, registrado como um programa de verdade
    home = os.path.join(folder, "Faxina Falso")
    os.makedirs(home)
    data = os.path.join(f.ROAMING, "Faxina Falso")
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, "dados.bin"), "wb") as out:
        out.write(b"x" * 9000)
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\FaxinaFalso"
    script = os.path.join(home, "remover.cmd")
    with open(script, "w") as out:
        out.write('@reg delete "HKCU\\%s" /f\n' % key)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        for name, value in (("DisplayName", "Faxina Falso 1.0.0"), ("UninstallString", '"%s"' % script), ("InstallLocation", home)):
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    apps = f.installed_apps()
    app = next(a for a in apps if a["name"] == "Faxina Falso 1.0.0")
    app["app"] = f.du(app["folder"])
    play(lambda: f.screen_uninstall(app, apps), [("Encontrei", "enter"), ("não, voltar", "s"), ("foi desinstalado", "x")])
    assert not f.still_installed(app) and not os.path.exists(data) and not os.path.exists(home)
    assert f.trash_info()[1] >= 2
    play(f.screen_trash, [("Não tem volta", "s"), ("Lixeira vazia", "x")])
    shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    if REAL:
        assert os.name == "nt" and os.environ.get("CI"), "estes testes esvaziam a Lixeira: só rodam no GitHub"
        tests = [test_real_windows]
    else:
        tests = [test_guards, test_clean, test_apps, test_other_screens, test_widths]
    try:
        for test in tests:
            test()
            print("ok", test.__name__)
    finally:
        if not REAL:
            shutil.rmtree(H, ignore_errors=True)
