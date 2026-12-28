"""Gera os prints de docs/prints com as telas reais dos dois programas e dados fictícios.

  python3 ferramentas/prints.py      (no Mac, com o Google Chrome instalado)
"""
import html
import importlib
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "prints")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WORK = tempfile.mkdtemp()
os.environ.update(FAXINA_HOME=os.path.join(WORK, "casa"), COLORTERM="truecolor")
os.makedirs(os.environ["FAXINA_HOME"])
sys.dont_write_bytecode = True
GB, MB = 1e9, 1e6


def to_html(text):
    out, opened = "", False
    for part in re.split(r"(\x1b\[[0-9;?]*[A-Za-z])", text):
        color = re.fullmatch(r"\x1b\[38;2;(\d+);(\d+);(\d+)m", part)
        if color:
            out += ("</span>" if opened else "") + '<span style="color:rgb(%s,%s,%s)">' % color.groups()
            opened = True
        elif part == "\x1b[0m" and opened:
            out, opened = out + "</span>", False
        elif not part.startswith("\x1b"):
            # cada caractere especial ocupa exatamente uma coluna
            out += "".join(html.escape(c) if ord(c) < 0x2000 else "<i>%s</i>" % c for c in part)
    return out


def shoot(name, lines, windows):
    dots = "" if windows else "".join('<b style="background:%s"></b>' % c for c in ("#ff5f57", "#febc2e", "#28c840"))
    page = """<meta charset=utf8><style>body{margin:0;padding:24px;background:linear-gradient(135deg,#2b1f4d,#16324a)}
    div{background:#14141f;border-radius:12px;box-shadow:0 12px 34px #0009;overflow:hidden}
    p{margin:0;height:34px;background:#20202e;color:#8f91ad;font:13px/34px -apple-system;text-align:center;position:relative}
    b{display:inline-block;width:12px;height:12px;border-radius:50%%;margin:11px 0 0 8px;float:left}
    pre{margin:0;padding:4px 14px 16px;font:15px/18px Menlo;color:#eee}i{display:inline-block;width:1ch;font-style:normal;overflow:visible}
    </style><div><p>%s%s</p><pre>%s</pre></div>""" % (dots, "Faxina Win" if windows else "Faxina Mac", to_html("\n".join(lines)))
    source = os.path.join(WORK, name + ".html")
    with open(source, "w", encoding="utf-8") as f:
        f.write(page)
    target = os.path.join(OUT, name + ".png")
    if os.path.exists(target):
        os.unlink(target)
    size = "--window-size=%d,%d" % (976, 48 + 34 + 20 + 18 * len(lines))
    chrome = subprocess.Popen([CHROME, "--headless=new", "--user-data-dir=" + os.path.join(WORK, "chrome-" + name), "--hide-scrollbars",
                               size, "--force-device-scale-factor=1.5", "--screenshot=" + target, "file://" + source],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if chrome.poll() is not None or (os.path.exists(target) and os.path.getsize(target)):
            break
        time.sleep(.5)
    time.sleep(.5)
    chrome.kill()
    return name, os.path.exists(target)


def scenes(folder, module, prefix):
    sys.path.insert(0, os.path.join(ROOT, folder))
    f = importlib.import_module(module)
    windows = prefix == "win"
    frames, keys = [], []
    f.shutil.get_terminal_size = lambda default=None: os.terminal_size((100, 40))
    f.draw = lambda lines: frames.append(list(lines))
    f.key = lambda timeout=None: keys.pop(0) if keys else "q"
    f.flush_keys = lambda: None
    f.INTERACTIVE = True
    f.disk = lambda: (512 * GB, 381 * GB, 131 * GB)
    f.memory = lambda: {"total": 16 * GB, "used": 9.4 * GB, "swap": 1.2 * GB, "free": 6.6 * GB, "commit": 12 * GB}
    out = {}

    f.home()
    out["menu"] = frames[-1]

    cats = f.categories()
    values = ([1.8 * GB, 240 * MB, 1.1 * GB, 620 * MB, 2.7 * GB, 9 * MB, 740 * MB, 160 * MB, 31 * MB, 0, 95 * MB] if windows else
              [410 * MB, 886 * MB, 2.7 * GB, 7 * MB, 370 * MB, 1.4 * GB, 243 * MB, 0, 95 * MB])
    assert len(cats) == len(values)
    for c, v in zip(cats, values):
        c.sizes, c.paths = {"x": v}, ["x"] if v else []
    chosen = [i for i, c in enumerate(cats) if c.on and c.total]
    top = ["  " + f.paint("Encontrei ", f.GRAY) + f.paint(f.human(sum(values)), f.GREEN, True)
           + f.paint(". Caches de apps abertos ficaram de fora.", f.GRAY), ""]
    f.pick("Limpeza de arquivos", cats, f.cat_row, top, True, chosen, "Enter limpar marcados")
    out["limpeza"] = frames[-1]

    picked = [cats[i] for i in chosen]
    live = f.Live("Limpando seu PC" if windows else "Limpando seu Mac", picked, sum(c.total for c in picked),
                  {id(c): c.total for c in picked}, True)
    goal = live.total * .64
    for c in picked:
        step = min(c.total, goal - live.done)
        live.add(c, step, step, os.path.join(f.HOME, "AppData" if windows else "Library", "Adobe", "Common", "Media Cache Files", "clipe_0231.cfa"))
        if step < c.total:
            break
        live.close(c)
    live.files, live.start, live.shown = 4812, time.time() - 7, .64
    live.show(True)
    out["progresso"] = frames[-1]

    apps = [("Editor de Vídeo 2027", 7, 9.2), ("Jogo de Corrida", 31.4, .2), ("Estúdio de Fotos 2026", 6.5, .8), ("Loja de Jogos", .3, 22.6),
            ("Navegador", 1.6, 2.1), ("Reuniões", 1.1, .9), ("Animação 3D", 2.0, .4), ("Planilhas", 1.9, .1), ("Mensagens", .4, .7)]
    rows = sorted(({"name": n, "app": a * GB, "data": d * GB} for n, a, d in apps), key=lambda a: -(a["app"] + a["data"]))
    biggest = rows[0]["app"] + rows[0]["data"]
    f.pick("%s que mais ocupam espaço" % ("Programas" if windows else "Apps"), rows, lambda a, on: f.app_row(a, biggest, on),
           hint="Enter apagar app   F ver a pasta" if windows else "Enter apagar app   F ver no Finder")
    out["apps"] = frames[-1]

    name = "Estúdio de Fotos 2026"
    if windows:
        found = [("Programa", "C:\\Program Files\\" + name, 6500), ("Cache e dados", "~\\AppData\\Local\\" + name, 620),
                 ("Dados do programa", "~\\AppData\\Roaming\\" + name, 180), ("Atalhos", "~\\Desktop\\%s.lnk" % name, .002)]
    else:
        found = [("Aplicativo", "/Applications/%s.app" % name, 6500), ("Dados do app", "~/Library/Application Support/" + name, 620),
                 ("Cache e logs", "~/Library/Caches/com.exemplo.fotos", 151), ("Preferências", "~/Library/Preferences/com.exemplo.fotos.plist", .02),
                 ("Início e sistema", "~/Library/LaunchAgents/com.exemplo.fotos.plist", .004)]
    items = [{"group": g, "path": p, "size": s * MB, "locked": False} for g, p, s in found]
    top = ["  " + f.paint("Encontrei ", f.GRAY) + f.paint("%d itens" % len(items), f.CYAN, True) + f.paint(", somando ", f.GRAY)
           + f.paint(f.human(sum(x["size"] for x in items)), f.PINK, True), ""]
    f.pick("Apagar " + name, items, f.left_row, top, True, range(len(items)), "Enter apagar")
    out["apagar"] = frames[-1]
    return [(prefix + "-" + k, v, windows) for k, v in out.items()]


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    jobs = scenes("mac", "faxina", "mac") + scenes("windows", "faxina_win", "win")
    with ThreadPoolExecutor(3) as pool:
        for name, ok in pool.map(lambda job: shoot(*job), jobs):
            print("ok" if ok else "FALHOU", name)
    subprocess.run(["rm", "-rf", WORK])
