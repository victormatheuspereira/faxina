#!/usr/bin/env python3
"""FaxinaMac: limpeza e otimização do macOS, direto no terminal.

Uso:
  python3 faxina.py              abre o app interativo
  python3 faxina.py --simular    abre o app sem apagar nada de verdade
  python3 faxina.py --relatorio  só imprime um relatório (não apaga nada)
  python3 faxina.py --versao     mostra a versão

Regras de segurança:
  - nada é apagado sem uma confirmação sua na tela;
  - caches de apps abertos são ignorados;
  - senhas, cookies, logins, documentos e projetos nunca entram na limpeza;
  - arquivos seus e aplicativos vão para a Lixeira, de onde dá para voltar.
"""
import math
import os
import plistlib
import re
import select
import shutil
import signal
import subprocess
import sys
import termios
import time
import tty
import unicodedata
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait

FAKE_HOME = os.environ.get("FAXINA_HOME")  # usado só pelos testes
HOME = os.path.realpath(FAKE_HOME or os.path.expanduser("~"))
LIB = os.path.join(HOME, "Library")
SUPPORT = os.path.join(LIB, "Application Support")
CACHES = os.path.join(LIB, "Caches")
TRASH = os.path.join(HOME, ".Trash")
HISTORY = os.path.join(LIB, "Logs", "FaxinaMac.log")
TEMP = os.path.join(HOME, "tmp") if FAKE_HOME else os.path.realpath(os.environ.get("TMPDIR") or "/tmp")
SIMULATE = "--simular" in sys.argv
VERSION = "1.0.0"
DAY = 86400
ROOT = os.path.join(HOME, "raiz") if FAKE_HOME else ""  # nos testes, o "/" também é fictício
APPS = ROOT + "/Applications"

# ───────────────────────────── aparência ─────────────────────────────
TRUECOLOR = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
RESET, BOLD = "\x1b[0m", "\x1b[1m"
PINK, VIOLET, CYAN = (255, 121, 198), (150, 130, 255), (90, 215, 255)
GREEN, YELLOW, RED = (95, 225, 150), (255, 205, 95), (255, 105, 120)
WHITE, GRAY, DARK = (240, 240, 250), (150, 152, 175), (75, 78, 100)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def fg(c):
    if TRUECOLOR:
        return "\x1b[38;2;%d;%d;%dm" % c
    r, g, b = (round(x / 255 * 5) for x in c)
    return "\x1b[38;5;%dm" % (16 + 36 * r + 6 * g + b)


def paint(text, color, bold=False):
    return (BOLD if bold else "") + fg(color) + text + RESET


def mix(a, b, t):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def gradient(text, a=PINK, b=CYAN, bold=True):
    n = max(1, len(text) - 1)
    out = "".join(fg(mix(a, b, i / n)) + ch for i, ch in enumerate(text))
    return (BOLD if bold else "") + out + RESET


def clean(text):
    """Tira caracteres de controle de nomes de arquivo antes de exibir."""
    return "".join(c if c.isprintable() else "?" for c in unicodedata.normalize("NFC", text))


def width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in ANSI.sub("", text)
               if not unicodedata.combining(c))


def clip(line, size):
    """Corta uma linha colorida sem quebrar os códigos de cor."""
    if width(line) <= size:
        return line
    out, used = "", 0
    for part in re.split(r"(\x1b\[[0-9;?]*[A-Za-z])", line):
        if part.startswith("\x1b"):
            out += part
            continue
        for ch in part:
            if used + width(ch) > size:
                return out + RESET
            out, used = out + ch, used + width(ch)
    return out + RESET


def fit(text, size, right=False):
    """Corta ou completa um texto sem cores até ter exatamente `size` colunas."""
    text = clean(text)
    if width(text) > size:
        while text and width(text) > size - 1:
            text = text[:-1]
        text += "…"
    pad = " " * max(0, size - width(text))
    return pad + text if right else text + pad


def fit_path(path, size):
    path = clean(path.replace(HOME, "~", 1))
    if width(path) > size:
        while path and width(path) > size - 1:
            path = path[1:]
        path = "…" + path
    return fit(path, size)


def human(n):
    n = float(max(0, n))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return ("%d %s" % (n, unit) if unit in ("B", "KB") else "%.1f %s" % (n, unit)).replace(".", ",")
        n /= 1000


def size_color(n):
    return RED if n >= 5e9 else YELLOW if n >= 1e9 else GREEN


def bar(ratio, size=24, a=VIOLET, b=CYAN):
    ratio = min(1, max(0, ratio))
    full = round(ratio * size)
    if ratio > 0 and full == 0:
        full = 1
    done = "".join(fg(mix(a, b, i / max(1, size - 1))) + "█" for i in range(full))
    return done + fg(DARK) + "░" * (size - full) + RESET


def smooth_bar(ratio, size, now):
    """Barra com avanço fino (oitavos de bloco) e um brilho que passa por ela."""
    eighths = int(min(1, max(0, ratio)) * size * 8)
    full, rest = divmod(eighths, 8)
    glow = (now * 45) % (size + 20) - 10
    out = "".join(fg(mix(mix(PINK, CYAN, i / max(1, size - 1)), (255, 255, 255), max(0, 1 - abs(i - glow) / 5) * .6)) + "█"
                  for i in range(full))
    if full < size and rest:
        out += fg(mix(PINK, CYAN, full / size)) + " ▏▎▍▌▋▊▉"[rest]
        full += 1
    return out + fg(DARK) + "░" * (size - full) + RESET


def level_bar(ratio, size=24):
    end = RED if ratio > .9 else YELLOW if ratio > .75 else GREEN
    return bar(ratio, size, mix(end, (40, 40, 70), .45), end)


def cols():
    return min(110, max(48, shutil.get_terminal_size((96, 32)).columns))


def rows():
    return max(18, shutil.get_terminal_size((96, 32)).lines)


def box(title, lines, color=VIOLET):
    w = cols() - 4
    title = title if width(title) <= w - 6 else fit(title, w - 6)
    out = ["  " + fg(color) + "╭─ " + RESET + paint(title, WHITE, True) + " "
           + fg(color) + "─" * max(0, w - width(title) - 5) + "╮" + RESET]
    for line in lines:
        line = clip(line, w - 3)
        out.append("  " + fg(color) + "│" + RESET + " " + line
                   + " " * max(0, w - 3 - width(line)) + fg(color) + "│" + RESET)
    out.append("  " + fg(color) + "╰" + "─" * (w - 2) + "╯" + RESET)
    return out


def header(subtitle):
    tag = paint("  MODO SIMULAÇÃO", YELLOW, True) if SIMULATE else ""
    return ["", "  " + gradient("✦ F A X I N A   M A C ✦") + tag,
            "  " + paint(subtitle, GRAY), ""]


LOGO = ["█▀▀ ▄▀█ ▀▄▀ █ █▄ █ ▄▀█   █▀▄▀█ ▄▀█ █▀▀",
        "█▀  █▀█ █ █ █ █ ▀█ █▀█   █ ▀ █ █▀█ █▄▄"]


# ───────────────────────────── terminal ──────────────────────────────
class Screen:
    def __enter__(self):
        self.fd = sys.stdin.fileno()
        self.old = termios.tcgetattr(self.fd)
        tty.setcbreak(self.fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[2J")
        sys.stdout.flush()
        return self

    def __exit__(self, *_):
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)
        sys.stdout.write(RESET + "\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()


def draw(lines):
    wide, limit = shutil.get_terminal_size((96, 32))
    limit -= 1
    sys.stdout.write("\x1b[H" + "".join(clip(l, wide) + RESET + "\x1b[K\n" for l in lines[:limit]) + "\x1b[J")
    sys.stdout.flush()


def key(timeout=None):
    """Lê uma tecla. Devolve None se o tempo acabar."""
    if not select.select([sys.stdin], [], [], timeout)[0]:
        return None
    data = os.read(sys.stdin.fileno(), 1)
    if not data:
        return "q"
    if data == b"\x1b":
        seq = b""
        while len(seq) < 6 and select.select([sys.stdin], [], [], .03)[0]:
            seq += os.read(sys.stdin.fileno(), 1)
            if len(seq) > 1 and (seq[-1:].isalpha() or seq[-1:] == b"~"):
                break
        return {b"[A": "up", b"[B": "down", b"OA": "up", b"OB": "down", b"[C": "enter", b"[D": "esc",
                b"[5~": "pgup", b"[6~": "pgdn", b"": "esc"}.get(seq, "")
    if data in (b"\r", b"\n"):
        return "enter"
    if data in (b"\x7f", b"\x08"):
        return "esc"
    return data.decode("latin-1").lower()


def flush_keys():
    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)


def progress(title, done, total, detail=""):
    spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(time.time() * 10) % 10]
    if not INTERACTIVE:
        return
    draw(header(title) + [
        "  " + paint(spin, PINK, True) + "  " + smooth_bar(done / max(1, total), cols() - 18, time.time())
        + paint("  %3d%%" % (100 * done / max(1, total)), WHITE, True), "",
        "     " + paint(fit(detail, cols() - 10), GRAY)])


def message(title, lines, color=GREEN):
    draw(header(title) + box(title, lines, color) + ["", "  " + paint("Aperte qualquer tecla para voltar", GRAY)])
    flush_keys()
    key()


def confirm(title, lines, color=YELLOW):
    draw(header("Confirmação") + box(title, lines, color) + ["",
         "  " + paint(" S ", GREEN, True) + paint("sim, pode fazer     ", WHITE)
         + paint(" N ", RED, True) + paint("não, voltar", WHITE)])
    flush_keys()
    while True:
        k = key()
        if k == "s":
            return True
        if k in ("n", "esc", "q"):
            return False


def pick(title, items, render, top=(), multi=False, chosen=(), hint="", keys=""):
    """Lista com setas. Devolve (tecla, índice, marcados)."""
    pos, start, marked = 0, 0, set(chosen)
    while True:
        view = max(4, rows() - len(top) - 10)
        start = min(max(start, pos - view + 1), pos)
        body = []
        for i in range(start, min(len(items), start + view)):
            on = i == pos
            mark = ""
            if multi:
                mark = paint("◉ ", GREEN, True) if i in marked else paint("○ ", DARK)
            body.append((paint("❯ ", PINK, True) if on else "  ") + mark + render(items[i], on))
        extra = "  (%d de %d)" % (pos + 1, len(items)) if len(items) > view else ""
        tips = "↑↓ mover   " + ("espaço marcar   T todos   " if multi else "") + hint + "   Q voltar"
        draw(header(title) + list(top) + box(title + extra, body) + ["", "  " + paint(tips, GRAY)])
        k = key(1)
        if k is None:
            continue
        if k in ("up", "k"):
            pos = (pos - 1) % len(items)
        elif k in ("down", "j"):
            pos = (pos + 1) % len(items)
        elif k == "pgup":
            pos = max(0, pos - view)
        elif k == "pgdn":
            pos = min(len(items) - 1, pos + view)
        elif k == " " and multi:
            marked ^= {pos}
        elif k == "t" and multi:
            marked = set() if len(marked) == len(items) else set(range(len(items)))
        elif k in ("q", "esc"):
            return "q", pos, marked
        elif k == "enter" or (k and k in keys):
            return k, pos, marked


# ───────────────────────────── sistema ───────────────────────────────
def run(cmd, timeout=60):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                              timeout=timeout).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def disk():
    st = os.statvfs(HOME)
    total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
    return total, total - free, free


def memory():
    total = int(run(["/usr/sbin/sysctl", "-n", "hw.memsize"]) or 1)
    text = run(["/usr/bin/vm_stat"])
    found = re.search(r"page size of (\d+)", text)
    page = int(found.group(1)) if found else 16384
    v = {k.strip('" '): int(n) * page for k, n in re.findall(r"^(.+?):\s+(\d+)\.", text, re.M)}
    app = max(0, v.get("Anonymous pages", 0) - v.get("Pages purgeable", 0))
    wired, comp = v.get("Pages wired down", 0), v.get("Pages occupied by compressor", 0)
    cached = v.get("File-backed pages", 0) + v.get("Pages purgeable", 0)
    swap = re.search(r"used = ([\d.,]+)M", run(["/usr/sbin/sysctl", "-n", "vm.swapusage"]))
    return {"total": total, "used": app + wired + comp, "app": app, "wired": wired, "comp": comp,
            "cached": cached, "swap": float(swap.group(1).replace(",", ".")) * 1048576 if swap else 0}


def du(path):
    """Tamanho real em disco, sem seguir links nem sair do volume."""
    out = run(["/usr/bin/du", "-skx", path], 180).split("\t")[0].strip()
    return int(out) * 1024 if out.isdigit() else 0


def measure(paths, title):
    """Mede vários caminhos ao mesmo tempo, mostrando o progresso."""
    sizes = {}
    if not paths:
        return sizes
    with ThreadPoolExecutor(8) as pool:
        jobs = {pool.submit(du, p): p for p in paths}
        for n, job in enumerate(as_completed(jobs), 1):
            sizes[jobs[job]] = job.result()
            progress(title, n, len(paths), os.path.basename(jobs[job]))
    return sizes


def listdir(path):
    try:
        return [os.path.join(path, n) for n in sorted(os.listdir(path))]
    except OSError:
        return []


def bundle_info(app):
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
        return str(info.get("CFBundleIdentifier", "")), str(info.get("CFBundleName", ""))
    except Exception:
        return "", ""


def outer_app(command):
    found = re.match(r"(/.*?\.app)(?:/|$)", command)
    return found.group(1) if found else None


def processes():
    out = []
    for line in run(["/bin/ps", "-axo", "pid=,ppid=,rss=,comm="]).splitlines():
        part = line.split(None, 3)
        if len(part) == 4:
            out.append((int(part[0]), int(part[1]), int(part[2]) * 1024, part[3]))
    return out


def running_names():
    """Identificadores, nomes e fabricantes de tudo que está aberto agora."""
    names = set()
    for app in {outer_app(p[3]) for p in processes()} - {None}:
        bid, name = bundle_info(app)
        names.update(x.lower() for x in (bid, name, os.path.basename(app)[:-4]) if x)
        part = bid.lower().split(".")
        if len(part) > 2 and part[1] != "apple":
            names.add(part[1])  # com.google.Chrome → google
    return names


def is_running(name, names):
    name = name.lower()
    if name in names:
        return True
    return any("." in n and name.startswith(n + ".") for n in names)


# ───────────────────────────── limpeza ───────────────────────────────
# Pastas de cache que não valem a pena ou não são cache de verdade.
CACHE_SKIP = ("com.apple.", "cloudkit", "ms-playwright", "puppeteer", "claude", "familycircle", "geoservices",
              "homebrew", "pip", "yarn", "passkit", "adobe", "csxs")
WEB_CACHE = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
             "ShaderCache", "GrShaderCache", "GraphiteDawnCache")


class Category:
    def __init__(self, name, why, finder, on=True, trash=False):
        self.name, self.why, self.finder, self.on, self.trash = name, why, finder, on, trash
        self.paths, self.sizes = [], {}

    @property
    def total(self):
        return sum(self.sizes.values())


def find_app_caches(names):
    return [p for p in listdir(CACHES)
            if os.path.isdir(p) and not os.path.islink(p)
            and not os.path.basename(p).lower().startswith(CACHE_SKIP)
            and not is_running(os.path.basename(p), names)]


def find_web_caches(names):
    found = []
    for app in listdir(SUPPORT):
        base = os.path.basename(app)
        if os.path.islink(app) or base.lower().startswith("claude") or is_running(base, names):
            continue
        roots = [app]
        if base in ("Google", "BraveSoftware", "Microsoft Edge", "Arc"):
            for product in [app] + listdir(app):
                roots += [product] + [p for p in listdir(product)
                                      if os.path.basename(p) == "Default" or os.path.basename(p).startswith("Profile ")]
        for root in dict.fromkeys(roots):
            found += [os.path.join(root, c) for c in WEB_CACHE
                      if os.path.isdir(os.path.join(root, c)) and not os.path.islink(os.path.join(root, c))]
    return found


def adobe_open(names, *products):
    """Algum destes programas da Adobe está aberto? O Creative Cloud sozinho não conta."""
    return any(n.startswith(("adobe ", "com.adobe.")) and any(p in n for p in products) for n in names)


VIDEO = ("premiere", "after effects", "aftereffects", "media encoder", "adobe.ame", "audition", "prelude", "dynamiclink")
MEDIA_CACHE = ("Media Cache Files", "Media Cache", "Peak Files", "Analyzer Cache Files")
FONT_CACHE = ("CT Font Cache", "FontFeatureCache")
PREVIEWS = ("Adobe Premiere Pro Video Previews", "Adobe Premiere Pro Audio Previews")


def find_adobe_video(names):
    """Cache de mídia do Premiere e cache de disco do After Effects."""
    if adobe_open(names, *VIDEO):
        return []
    found = [os.path.join(SUPPORT, "Adobe", "Common", n) for n in MEDIA_CACHE]
    for product in listdir(os.path.join(CACHES, "Adobe")):
        if os.path.basename(product).lower() in ("after effects", "premiere pro", "adobe media encoder", "audition"):
            found.append(product)
    return [p for p in found if os.path.isdir(p) and not os.path.islink(p)]


def find_adobe_design(names):
    """Cache de fontes e temporários do Photoshop e do Bridge. A recuperação automática nunca entra."""
    if adobe_open(names, "photoshop", "bridge"):
        return []
    found = [os.path.join(app, n) for app in listdir(os.path.join(SUPPORT, "Adobe")) for n in FONT_CACHE
             if os.path.basename(app).startswith(("Adobe Photoshop", "Bridge"))]
    found = [p for p in found if os.path.isdir(p)]
    found += [p for p in listdir(TEMP) if os.path.basename(p).startswith("Photoshop Temp") and os.path.isfile(p)]
    return [p for p in found if not os.path.islink(p)]


def find_previews(names):
    """Prévias de render que o Premiere guarda ao lado dos projetos."""
    if adobe_open(names, *VIDEO):
        return []
    found = []
    for base in ("Desktop", "Documents", "Movies"):
        top = os.path.join(HOME, base)
        for root, dirs, _ in os.walk(top):
            found += [os.path.join(root, d) for d in dirs if d in PREVIEWS and not os.path.islink(os.path.join(root, d))]
            deep = os.path.relpath(root, top).count(os.sep) >= 6
            dirs[:] = [] if deep else [d for d in dirs if d not in PREVIEWS and d != "node_modules" and not d.startswith(".")
                                       and not d.endswith((".app", ".photoslibrary"))]
    return found


def find_dev(names):
    options = [".npm/_cacache", "Library/Caches/Homebrew", "Library/Caches/pip",
               "Library/Caches/Yarn", ".gradle/caches", ".cache/pip"]
    return [os.path.join(HOME, p) for p in options if os.path.isdir(os.path.join(HOME, p))]


def find_xcode(names):
    if "xcode" in names:
        return []
    return listdir(os.path.join(LIB, "Developer/Xcode/DerivedData"))


def find_logs(names):
    limit, found = time.time() - 7 * DAY, []
    for root, dirs, files in os.walk(os.path.join(LIB, "Logs")):
        for f in files:
            p = os.path.join(root, f)
            try:
                if p != HISTORY and not os.path.islink(p) and os.lstat(p).st_mtime < limit:
                    found.append(p)
            except OSError:
                pass
    return found


def find_installers(names):
    limit = time.time() - 30 * DAY
    return [p for p in listdir(os.path.join(HOME, "Downloads"))
            if p.lower().endswith((".dmg", ".pkg", ".iso", ".xip")) and os.path.isfile(p)
            and not os.path.islink(p) and os.lstat(p).st_mtime < limit]


def categories():
    return [
        Category("Cache dos aplicativos", "Os apps recriam sozinhos quando precisam", find_app_caches),
        Category("Cache web dos apps", "Não mexe em logins nem em cookies", find_web_caches),
        Category("Adobe: cache de vídeo", "Premiere, After Effects e Media Encoder recriam", find_adobe_video),
        Category("Adobe: Photoshop e Bridge", "Cache de fontes e arquivos temporários", find_adobe_design),
        Category("Cache de programação", "npm, Homebrew, pip e Gradle", find_dev),
        Category("Compilações do Xcode", "O Xcode compila de novo quando precisar", find_xcode),
        Category("Logs antigos", "Registros com mais de 7 dias", find_logs),
        Category("Instaladores antigos", "Downloads com mais de 30 dias → Lixeira", find_installers, False, True),
        Category("Adobe: prévias de render", "Terá de renderizar de novo no Premiere → Lixeira", find_previews, False, True),
    ]


def scan():
    names, cats = running_names(), categories()
    for c in cats:
        c.paths = c.finder(names)
    logs = next(c for c in cats if c.finder is find_logs)
    logs.sizes = {p: os.lstat(p).st_blocks * 512 for p in logs.paths if os.path.lexists(p)}
    owner = {p: c for c in cats if c is not logs for p in c.paths}
    live = Live("Procurando o que pode ser limpo", cats, len(owner), {id(c): len(c.paths) for c in cats if c is not logs})
    with ThreadPoolExecutor(8) as pool:
        jobs = {pool.submit(du, p): p for p in owner}
        waiting = set(jobs)
        while waiting:
            finished, waiting = wait(waiting, timeout=.06, return_when=FIRST_COMPLETED)
            for job in finished:
                p = jobs[job]
                owner[p].sizes[p] = job.result()
                live.add(owner[p], 1, job.result(), p)
            live.show()
    live.finish()
    for c in cats:
        c.on = c.on and c.total > 0
    return cats


def allowed(path):
    """Última trava: só apaga dentro das pastas de cache e log conhecidas."""
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    if os.path.dirname(real) == TRASH:
        return True
    if os.path.islink(path):
        return False
    roots = [CACHES, os.path.join(LIB, "Logs"), os.path.join(LIB, "Developer/Xcode/DerivedData")]
    if any(real.startswith(r + os.sep) for r in roots):
        return True
    if real in [os.path.join(HOME, p) for p in (".npm/_cacache", ".gradle/caches", ".cache/pip")]:
        return True
    if os.path.dirname(real) == TEMP and os.path.basename(real).startswith("Photoshop Temp"):
        return True
    if real.startswith(SUPPORT + os.sep):
        rel = os.path.relpath(real, SUPPORT)
        return rel in ["Adobe/Common/" + n for n in MEDIA_CACHE] or (
            rel.startswith(("Adobe/Adobe Photoshop", "Adobe/Bridge")) and rel.count(os.sep) == 2
            and os.path.basename(rel) in FONT_CACHE) or any(rel.endswith(os.sep + c) for c in WEB_CACHE)
    return False


def remove(path, tick=lambda size, name: None):
    """Apaga um cache arquivo por arquivo. Devolve quantos itens não saíram."""
    if not allowed(path):
        return 1
    failed = 0

    def drop(item):
        nonlocal failed
        try:
            size = os.lstat(item).st_blocks * 512
            if not SIMULATE:
                os.unlink(item)
            tick(size, item)
        except FileNotFoundError:
            pass
        except OSError:
            failed += 1

    if os.path.islink(path) or not os.path.isdir(path):
        drop(path)
        return failed
    for root, dirs, files in os.walk(path, topdown=False):  # não segue links
        for name in files:
            drop(os.path.join(root, name))
        for name in dirs:
            item = os.path.join(root, name)
            if os.path.islink(item):
                drop(item)
            elif not SIMULATE:
                try:
                    os.rmdir(item)
                except OSError:
                    pass
    if not SIMULATE:
        try:
            os.rmdir(path)
        except OSError:
            pass
    return failed


def to_trash(path):
    """Manda para a Lixeira (nunca apaga direto)."""
    if SIMULATE:
        return True
    if FAKE_HOME:
        bin_ = os.path.join(HOME, ".Trash")
        os.makedirs(bin_, exist_ok=True)
        shutil.move(path, os.path.join(bin_, "%d-%s" % (time.time_ns(), os.path.basename(path))))
    else:
        run(["/usr/bin/trash", path], 120)
    return not os.path.lexists(path)


def record(text):
    if SIMULATE:
        return
    try:
        os.makedirs(os.path.dirname(HISTORY), exist_ok=True)
        with open(HISTORY, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M  ") + text + "\n")
    except OSError:
        pass


class Live:
    """Tela de progresso ao vivo, com uma linha por categoria."""

    def __init__(self, title, cats, total, goals, cleaning=False):
        self.title, self.cats, self.total, self.goals, self.cleaning = title, cats, max(1, total), goals, cleaning
        self.done = self.bytes = self.files = 0
        self.part = {id(c): [0, 0] for c in cats}  # andamento e bytes de cada categoria
        self.shown = 0.0
        self.name, self.now, self.closed = "", None, set()
        self.verb = ("Seria liberado " if SIMULATE else "Já liberado ") if cleaning else "Encontrado "
        self.start = self.last = time.time()

    def add(self, cat, step, size, name):
        self.done += step
        self.bytes += size
        self.files += 1
        self.part[id(cat)][0] += step
        self.part[id(cat)][1] += size
        self.name, self.now = name, cat

    def close(self, cat):
        self.closed.add(id(cat))

    def show(self, force=False):
        now = time.time()
        if not INTERACTIVE or (not force and now - self.last < .04):
            return
        real = min(1, self.done / self.total)
        # a barra desliza até o valor real e nunca passa dele
        self.shown = min(real, self.shown + max(.004, (real - self.shown) * .3))
        self.last = now
        spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(now * 12) % 10]
        size, pulse = cols() - 18, (1 + math.sin(now * 5)) / 2
        lines = header(self.title)
        body = ["", smooth_bar(self.shown, size, now) + paint(" %4d%%" % int(self.shown * 100 + 1e-6), WHITE, True), "",
                paint(self.verb, GRAY) + paint(human(self.bytes), GREEN, True)
                + paint("    itens ", GRAY) + paint(str(self.files), CYAN, True)
                + paint("    tempo ", GRAY) + paint("%ds" % (now - self.start), VIOLET, True),
                paint(spin, mix(PINK, CYAN, pulse), True) + " " + paint(fit_path(self.name, cols() - 12), GRAY), ""]
        for c in self.cats:
            done, amount = self.part[id(c)]
            goal = self.goals.get(id(c), 0)
            ended = id(c) in self.closed or (not self.cleaning and done >= goal)
            ratio = 1 if ended else done / max(1, goal)
            icon = paint("✓", GREEN, True) if ended else paint(spin, PINK, True) if done or c is self.now else paint("·", DARK)
            value = amount if self.cleaning else c.total
            body.append(icon + " " + paint(fit(c.name, 27), WHITE if done or ended else GRAY) + bar(ratio, max(10, cols() - 54), VIOLET, PINK)
                        + paint(fit(human(value) if value or not ended else "nada", 11, True), size_color(value) if value else DARK, True))
        draw(lines + box("Faxina em andamento" if self.cleaning else "Varredura", body + [""], PINK if self.cleaning else VIOLET))

    def finish(self):
        """Completa a animação depois que o trabalho já terminou."""
        if not INTERACTIVE:
            return
        self.done, self.name = self.total, "Tudo pronto"
        self.closed.update(id(c) for c in self.cats)
        while self.shown < 1:
            self.show(True)
            time.sleep(.03)
        time.sleep(.4)


def clean_categories(cats):
    """Limpa as categorias. Devolve (bytes liberados, bytes na Lixeira, itens que ficaram)."""
    names = running_names()  # confere de novo: algum app pode ter sido aberto
    live = Live("Limpando seu Mac", cats, sum(c.total for c in cats), {id(c): c.total for c in cats}, True)
    freed = trashed = failed = 0
    for c in cats:
        valid = set(c.finder(names))
        live.now = c
        live.show(True)
        for p in c.paths:
            if p not in valid:
                failed += os.path.lexists(p)
            elif c.trash:
                if to_trash(p):
                    trashed += c.sizes.get(p, 0)
                    live.add(c, c.sizes.get(p, 0), c.sizes.get(p, 0), p)
                else:
                    failed += 1
                live.show()
            else:
                def tick(size, name, c=c):
                    nonlocal freed
                    freed += size
                    live.add(c, size, size, name)
                    live.show()
                failed += remove(p, tick)
        live.close(c)
    live.finish()
    record("Limpeza: %s liberados, %s para a Lixeira (%s)" % (human(freed), human(trashed), ", ".join(c.name for c in cats)))
    return freed, trashed, failed


# ───────────────────────────── aplicativos ───────────────────────────
def installed_apps():
    found = []
    for base in (APPS, os.path.join(HOME, "Applications")):
        for p in listdir(base):
            if p.endswith(".app"):
                found.append(p)
            elif os.path.isdir(p) and not os.path.islink(p):
                found += [q for q in listdir(p) if q.endswith(".app")]
    return [p for p in found if not os.path.islink(p)]


def app_home(app):
    """A pasta do app, quando ele mora em uma só dele (/Applications/Adobe X 2026/), ou o próprio app."""
    folder = os.path.dirname(app)
    if os.path.dirname(folder) != APPS:
        return app
    label = re.escape(os.path.basename(app)[:-4])
    part = bundle_info(app)[0].split(".")
    maker = re.escape(part[1]) if len(part) > 2 else "$^"
    own = re.fullmatch(r"(?:%s )?%s(?: 20\d\d)?" % (maker, label), os.path.basename(folder), re.I)
    return folder if own else app


def app_name(app):
    home_ = app_home(app)
    return os.path.basename(home_ if home_ != app else app[:-4])


def app_version(app):
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            return str(plistlib.load(f).get("CFBundleShortVersionString", "")).split(".")[0]
    except Exception:
        return ""


def data_folders(app):
    """Pastas de dados que pertencem claramente a este app."""
    bid, name = bundle_info(app)
    label = os.path.basename(app)[:-4]
    part = bid.split(".")
    options = [os.path.join(SUPPORT, n) for n in (label, name, bid) if n]
    if len(part) == 3:
        options.append(os.path.join(SUPPORT, part[1], part[2]))  # Google/Chrome
    if bid:
        options.append(os.path.join(CACHES, bid))
    if bid == "com.lemon.lvoverseas":
        options.append(os.path.join(HOME, "Movies", "CapCut"))  # projetos e cache do CapCut
    out, seen = [], set()
    for p in options:
        try:
            st = os.stat(p)
        except OSError:
            continue
        if os.path.isdir(p) and (st.st_dev, st.st_ino) not in seen and os.path.basename(p) not in ("Adobe", "Google"):
            seen.add((st.st_dev, st.st_ino))
            out.append(p)
    return out


def locked(path):
    """O macOS protege as pastas de alguns apps, como o Chrome."""
    try:
        os.listdir(path)
        return False
    except OSError:
        return True


def heavy_apps():
    found = installed_apps()
    homes = {a: app_home(a) for a in found}
    folders = tuple(h + os.sep for a, h in homes.items() if h != a)
    # programas auxiliares dentro da pasta de outro app contam junto com ele
    apps = {a: data_folders(a) for a in found if homes[a] != a or not a.startswith(folders)}
    sizes = measure(list(dict.fromkeys([homes[a] for a in apps] + [d for ds in apps.values() for d in ds])), "Pesando seus aplicativos…")
    out = [{"path": a, "name": app_name(a), "app": sizes.get(homes[a], 0),
            "data": sum(sizes.get(d, 0) for d in ds),
            "locked": any(locked(d) for d in ds)} for a, ds in apps.items()]
    return sorted(out, key=lambda x: -(x["app"] + x["data"]))


GENERIC = {"assistant", "adobe", "google", "microsoft", "apple", "app", "helper", "launcher", "common", "electron", "caches", "logs",
           "preferences", "library", "application support", "system", "user", "users", "shared", "data", "update", "updater"}
SUFFIXES = (".plist", ".savedstate", ".binarycookies", ".lockfile", ".log", ".sfl3", ".sfl4")


def identity(app):
    """Identificador e nomes que pertencem a um app."""
    bid, name = bundle_info(app)
    names = {os.path.basename(app)[:-4].lower(), name.lower()}
    return bid.lower(), {n for n in names if len(n) > 2 and n not in GENERIC}


def leftovers(app):
    """Tudo que o app deixou no Mac, como lista de (grupo, caminho).

    Só entra o que tem exatamente o nome ou o identificador do app. O que outro
    app instalado também usa (por exemplo, duas versões do Photoshop) fica de fora.
    """
    bid, names = identity(app)
    others = [identity(a) for a in installed_apps() if a != app]
    names -= {n for _, theirs in others for n in theirs}
    if len(bid.split(".")) < 3 or bid.startswith("com.apple.") or any(bid == b for b, _ in others):
        bid = ""
    longer = [b for b, _ in others if bid and b.startswith(bid + ".")]
    data, cache, prefs, system = "Dados do app", "Cache e logs", "Preferências", "Início e sistema"
    lib = ROOT + "/Library"
    places = [(data, SUPPORT), (cache, CACHES), (cache, os.path.join(LIB, "Logs")), (prefs, os.path.join(LIB, "Preferences")),
              (prefs, os.path.join(LIB, "Preferences", "ByHost")), (prefs, os.path.join(LIB, "Saved Application State")),
              (cache, os.path.join(LIB, "HTTPStorages")), (data, os.path.join(LIB, "WebKit")), (data, os.path.join(LIB, "Cookies")),
              (data, os.path.join(LIB, "Containers")), (data, os.path.join(LIB, "Group Containers")),
              (data, os.path.join(LIB, "Application Scripts")), (system, os.path.join(LIB, "LaunchAgents")),
              (system, os.path.join(LIB, "Services")), (data, lib + "/Application Support"), (cache, lib + "/Caches"),
              (cache, lib + "/Logs"), (prefs, lib + "/Preferences"), (system, lib + "/LaunchAgents"),
              (system, lib + "/LaunchDaemons"), (system, lib + "/PrivilegedHelperTools"), (data, ROOT + "/Users/Shared")]

    def owned(item):
        low = os.path.basename(item).lower()
        for end in SUFFIXES:
            low = low[:-len(end)] if low.endswith(end) else low
        if low in names or (low.endswith(" settings") and low[:-9] in names):
            return True
        if not bid or any(b in low for b in longer):
            return False
        # com.empresa.app, com.empresa.app.helper, group.com.empresa.app, TEAM.com.empresa.app
        return low == bid or low.startswith(bid + ".") or low.endswith("." + bid) or "." + bid + "." in low

    found, part = [], bid.split(".")
    adobe = re.fullmatch(r"Adobe (.+?) 20\d\d", app_name(app))
    major = app_version(app)
    if adobe:  # Illustrator 2026 guarda em "Adobe Illustrator 30"
        names = {n for n in names if n.startswith("adobe ")} | {app_name(app).lower()}
        names |= {("adobe %s %s" % (adobe.group(1), major)).lower()} if major else set()
    for group, base in places:
        for item in listdir(base):
            low = os.path.basename(item).lower()
            if os.path.islink(item):
                continue
            if owned(item):
                found.append((group, item))
            elif len(part) == 3 and low == part[1] and os.path.isdir(item):  # Google/Chrome
                found += [(group, q) for q in listdir(item) if not os.path.islink(q)
                          and (os.path.basename(q).lower() == part[2] or owned(q))]
            elif low == "adobe" and app_name(app).startswith("Adobe ") and os.path.isdir(item):
                found += [(group, q) for q in listdir(item) if owned(q) and not os.path.islink(q)]
                # Premiere Pro 2026 guarda em "Premiere Pro/26.0"
                found += [(group, q) for q in (listdir(os.path.join(item, adobe.group(1))) if adobe else [])
                          if major and os.path.basename(q).startswith(major + ".") and not os.path.islink(q)]
    if bid == "com.lemon.lvoverseas" and os.path.isdir(os.path.join(HOME, "Movies", "CapCut")):
        found.append(("Seus projetos", os.path.join(HOME, "Movies", "CapCut")))
    out = dict((p, g) for g, p in reversed(found))
    inside = [p for p in out if any(p.startswith(q + os.sep) for q in out)]  # já vão junto com a pasta de cima
    return [("Aplicativo", app_home(app))] + [(g, p) for p, g in out.items() if p not in inside]


def finder_trash(paths):
    """Pede ao Finder para mover o que exige administrador. A senha é pedida pelo próprio macOS."""
    if SIMULATE or FAKE_HOME or not paths:
        return
    run(["/usr/bin/osascript", "-e", "on run argv", "-e", "set found to {}", "-e", "repeat with p in argv", "-e", "try",
         "-e", "set end of found to (POSIX file (contents of p)) as alias", "-e", "end try", "-e", "end repeat",
         "-e", 'with timeout of 600 seconds', "-e", 'tell application "Finder" to delete found', "-e", "end timeout",
         "-e", "end run"] + list(paths), 620)


def app_pids(app):
    inside = (app + os.sep, app_home(app) + os.sep)
    return [p[0] for p in processes() if p[3].startswith(inside)]


def own_apps():
    """Apps dentro dos quais a Faxina está rodando."""
    procs = {p[0]: p for p in processes()}
    mine, pid = set(), os.getpid()
    while pid and pid in procs:
        mine.add(outer_app(procs[pid][3]))
        pid = procs[pid][1]
    return mine - {None}


def heavy_memory():
    procs = processes()
    mine = own_apps()  # o próprio terminal não pode ser fechado daqui
    groups = {}
    for pid, _, rss, command in procs:
        app = outer_app(command)
        name = os.path.basename(app)[:-4] if app else os.path.basename(command)
        g = groups.setdefault(app or name, {"name": name, "path": app, "rss": 0, "count": 0})
        g["rss"] += rss
        g["count"] += 1
    for g in groups.values():
        g["closable"] = bool(g["path"] and g["path"].startswith(("/Applications/", HOME + "/Applications/",
                                                                 "/System/Applications/")) and g["path"] not in mine)
    return sorted(groups.values(), key=lambda g: -g["rss"])


def big_files(minimum=200 * 1024 * 1024):
    progress("Procurando arquivos grandes…", 1, 3, "Isso pode levar um minutinho")
    cmd = ["/usr/bin/find", "-x", HOME, "(", "-path", LIB, "-o", "-name", ".*", "-mindepth", "1", "-o",
           "-name", "*.app", "-o", "-name", "*.photoslibrary", "-o", "-name", "node_modules", ")", "-prune",
           "-o", "-type", "f", "-size", "+%dc" % minimum, "-print0"]
    out = []
    for p in run(cmd, 300).split("\0"):
        try:
            st = os.lstat(p)
        except (OSError, ValueError):
            continue
        real = st.st_blocks * 512  # arquivos só no iCloud ocupam zero
        if real >= minimum:
            out.append({"path": p, "size": real, "days": int((time.time() - st.st_mtime) / DAY)})
    return sorted(out, key=lambda f: -f["size"])


# ───────────────────────────── telas ─────────────────────────────────
def panel():
    total, used, free = disk()
    m = memory()
    size = max(14, cols() - 62)
    ram = m["used"] / m["total"]
    return box("Seu Mac agora", [
        paint("Disco    ", WHITE, True) + level_bar(used / total, size) + paint(" %3d%%  " % (100 * used / total), WHITE, True)
        + paint("%s livres de %s" % (human(free), human(total)), GRAY),
        paint("Memória  ", WHITE, True) + level_bar(ram, size) + paint(" %3d%%  " % (100 * ram), WHITE, True)
        + paint("%s em uso, swap %s" % (human(m["used"]), human(m["swap"])), GRAY)], CYAN)


def app_row(a, biggest, on=False):
    total, size = a["app"] + a["data"], max(8, cols() - (80 if cols() >= 90 else 49))
    return (paint(fit(a["name"], 25), WHITE if on else GRAY, on) + " " + bar(total / max(1, biggest), size, VIOLET, PINK)
            + paint(fit(human(total), 10, True), size_color(total), True)
            + (paint("  app " + fit(human(a["app"]), 9, True) + "  dados " + fit("protegido" if a.get("locked") else human(a["data"]), 9, True), GRAY)
               if cols() >= 90 else ""))


def mem_row(g, biggest, on=False):
    size = max(8, cols() - 66)
    return (paint(fit(g["name"], 28), WHITE if on else GRAY, on) + " " + bar(g["rss"] / max(1, biggest), size, VIOLET, CYAN)
            + paint(fit(human(g["rss"]), 10, True), size_color(g["rss"]), True)
            + paint("  %3d processo%s" % (g["count"], "s" if g["count"] > 1 else ""), GRAY))


def cat_row(c, on=False):
    return (paint(fit(c.name, 25), WHITE if on else GRAY, on)
            + paint(fit(human(c.total) if c.paths else "nada", 10, True), size_color(c.total) if c.total else DARK, True)
            + paint("  " + fit(c.why, cols() - 48), GRAY))


def screen_clean():
    cats = scan()
    if not any(c.total for c in cats):
        return message("Tudo limpinho", [paint("Não encontrei nada para limpar agora.", WHITE)])
    top = ["  " + paint("Encontrei ", GRAY) + paint(human(sum(c.total for c in cats)), GREEN, True)
           + paint(". Caches de apps abertos ficaram de fora.", GRAY), ""]
    chosen = {i for i, c in enumerate(cats) if c.on}
    k, _, marked = pick("Limpeza de arquivos", cats, cat_row, top, True, chosen, "Enter limpar marcados")
    selected = [cats[i] for i in sorted(marked) if cats[i].total]
    if k == "q" or not selected:
        return
    lines = [paint("• " + fit(c.name, 28), WHITE) + paint(fit(human(c.total), 10, True), GREEN, True)
             + paint("  vai para a Lixeira" if c.trash else "  apagado de vez", GRAY) for c in selected]
    if not confirm("Limpar %s?" % human(sum(c.total for c in selected)), lines):
        return
    freed, trashed, failed = clean_categories(selected)
    out = [paint("Seriam liberados " if SIMULATE else "Liberados ", WHITE) + paint(human(freed), GREEN, True)]
    if trashed:
        out.append(paint("Na Lixeira: %s (opção 9 esvazia)" % human(trashed), WHITE))
    if failed:
        out.append(paint("%d itens ficaram: em uso ou protegidos pelo macOS" % failed, YELLOW))
    message("Prontinho", out)


def screen_apps():
    apps = heavy_apps()
    if not apps:
        return message("Aplicativos", [paint("Nenhum aplicativo encontrado.", WHITE)])
    while apps:
        top = ["  " + paint("%d aplicativos somam " % len(apps), GRAY)
               + paint(human(sum(a["app"] + a["data"] for a in apps)), PINK, True), ""]
        biggest = apps[0]["app"] + apps[0]["data"]
        k, i, _ = pick("Apps que mais ocupam espaço", apps, lambda a, on: app_row(a, biggest, on), top,
                       hint="Enter apagar app   F ver no Finder", keys="f")
        a = apps[i]
        if k == "q":
            return
        if k == "f":
            run(["/usr/bin/open", "-R", a["path"]])
        elif screen_uninstall(a) and not SIMULATE:
            apps = [x for x in apps if os.path.isdir(x["path"])]


def quit_app(path):
    run(["/usr/bin/osascript", "-e", "on run argv", "-e", "tell application (item 1 of argv) to quit", "-e", "end run", path], 20)


def left_row(x, on=False):
    size = "protegido" if x["locked"] else human(x["size"])
    return (paint(fit(x["group"], 17), RED if x["group"] == "Seus projetos" else VIOLET)
            + paint(fit(size, 10, True), size_color(x["size"]), True) + "  "
            + paint(fit_path(x["path"], cols() - 42), WHITE if on else GRAY, on))


def screen_uninstall(a):
    """Tela de remoção completa. Devolve True se o app foi removido."""
    app, name = a["path"], clean(a["name"])
    if app in own_apps():
        message("Esse não dá agora", [paint("A Faxina está rodando dentro do %s." % name, WHITE)], YELLOW)
        return False
    if app_pids(app):
        if not confirm("%s está aberto" % name, [paint("Preciso fechar o app antes de apagar. Posso fechar?", WHITE),
                                                 paint("Fecha normalmente, como Cmd+Q.", GRAY)]):
            return False
        if not SIMULATE:
            progress("Fechando %s…" % name, 1, 2, name)
            quit_app(app)
            for _ in range(20):
                if not app_pids(app):
                    break
                time.sleep(.5)
            if app_pids(app):
                message("Ainda está aberto", [paint("Feche %s e tente de novo." % name, WHITE)], YELLOW)
                return False
    found = leftovers(app)
    sizes = measure([p for _, p in found], "Procurando tudo do %s…" % name)
    items = [{"group": g, "path": p, "size": sizes.get(p, 0), "locked": os.path.isdir(p) and locked(p)} for g, p in found]
    items = items[:1] + sorted(items[1:], key=lambda x: -x["size"])
    marked = set(range(len(items)))
    while True:
        top = ["  " + paint("Encontrei ", GRAY) + paint("%d itens" % len(items), CYAN, True) + paint(" deste app, somando ", GRAY)
               + paint(human(sum(x["size"] for x in items)), PINK, True), ""]
        k, i, marked = pick("Apagar %s" % name, items, left_row, top, True, marked, "F ver no Finder   Enter apagar", "f")
        if k == "q":
            return False
        if k == "f":
            run(["/usr/bin/open", "-R", items[i]["path"]])
            continue
        chosen = [items[n] for n in sorted(marked)]
        if not chosen:
            continue
        lines = [paint("%d itens, " % len(chosen), WHITE) + paint(human(sum(x["size"] for x in chosen)), PINK, True)
                 + paint(", vão para a Lixeira.", WHITE)]
        if 0 not in marked:
            lines.append(paint("O aplicativo está desmarcado: só as pastas marcadas saem.", YELLOW))
        if any(x["group"] == "Seus projetos" for x in chosen):
            lines.append(paint("ATENÇÃO: inclui os seus projetos do %s!" % name, RED, True))
        if name.startswith("Adobe "):
            lines.append(paint("O Creative Cloud pode continuar mostrando o app como instalado.", GRAY))
        lines += [paint("Dá para recuperar enquanto você não esvaziar a Lixeira.", GRAY)]
        if confirm("Quer mesmo apagar %s?" % name, lines, RED):
            break
    return uninstall(name, chosen, 0 in marked)


def uninstall(name, chosen, with_app):
    groups = {}
    for x in chosen:
        c = groups.setdefault(x["group"], Category(x["group"], "", None, trash=True))
        c.paths.append(x["path"])
        c.sizes[x["path"]] = x["size"]
    cats = list(groups.values())
    # cada item soma 1 ao total, para pastas vazias também andarem na barra
    live = Live("Apagando %s" % name, cats, sum(c.total + len(c.paths) for c in cats),
                {id(c): c.total + len(c.paths) for c in cats}, True)
    live.verb = "Iria para a Lixeira " if SIMULATE else "Já na Lixeira "
    live.show(True)
    stuck = []

    def moved(x):
        live.add(groups[x["group"]], x["size"] + 1, x["size"], x["path"])
        live.show(True)

    for n, x in enumerate(chosen):
        live.now, live.name = groups[x["group"]], x["path"]
        live.show(True)
        if to_trash(x["path"]):
            moved(x)
            continue
        if n == 0 and with_app:  # sem conseguir tirar o app, os dados dele ficam
            live.name = "O macOS pode pedir a sua senha para continuar"
            live.show(True)
            finder_trash([x["path"]])
            if os.path.lexists(x["path"]):
                message("Não consegui", [paint("O macOS não deixou apagar o app, então não mexi nos dados dele.", WHITE),
                                         paint("Ajustes > Privacidade e Segurança > Gerenciamento de Apps:", GRAY),
                                         paint("permita o Terminal e tente de novo.", GRAY)], RED)
                return False
            moved(x)
        else:
            stuck.append(x)
    if stuck:
        live.name = "O macOS pode pedir a sua senha para continuar"
        live.show(True)
        finder_trash([x["path"] for x in stuck])
        for x in stuck:
            if not os.path.lexists(x["path"]):
                moved(x)
        stuck = [x for x in stuck if os.path.lexists(x["path"])]
    total = live.bytes
    if stuck:
        time.sleep(.4)
    else:
        live.finish()
    record("App apagado: %s (%d itens, %s na Lixeira)" % (name, len(chosen) - len(stuck), human(total)))
    if SIMULATE:
        out = [paint("Simulação: nada foi movido.", WHITE)]
    else:
        out = [paint("%d itens na Lixeira, " % (len(chosen) - len(stuck)), WHITE) + paint(human(total), GREEN, True),
               paint("Para liberar o espaço, use a opção 9 (Esvaziar Lixeira).", GRAY)]
    if stuck:
        out += ["", paint("O macOS não deixou mover:", YELLOW)] + [paint(fit_path(x["path"], cols() - 10), GRAY) for x in stuck[:8]]
        out.append(paint("Dê Acesso Total ao Disco ao Terminal nos Ajustes para apagar também.", GRAY))
    message("Prontinho", out, YELLOW if stuck else GREEN)
    return with_app


def screen_memory():
    while True:
        groups = heavy_memory()[:40]
        m = memory()
        top = ["  " + paint("Apps ", GRAY) + paint(human(m["app"]), PINK, True) + paint("   Sistema ", GRAY)
               + paint(human(m["wired"]), VIOLET, True) + paint("   Comprimida ", GRAY) + paint(human(m["comp"]), YELLOW, True)
               + paint("   Cache ", GRAY) + paint(human(m["cached"]), CYAN, True), ""]
        biggest = groups[0]["rss"] if groups else 1
        k, i, _ = pick("Quem mais usa memória (aproximado)", groups, lambda g, on: mem_row(g, biggest, on), top,
                       hint="F fechar app   R atualizar", keys="fr")
        g = groups[i]
        if k == "q":
            return
        if k == "f":
            if not g["closable"]:
                message("Esse não", [paint("É do sistema ou é o app onde a Faxina está rodando.", WHITE)], YELLOW)
            elif confirm("Fechar %s?" % clean(g["name"]), [
                    paint("Fecha normalmente, como Cmd+Q. Se houver algo sem salvar, o app avisa.", WHITE)]):
                if not SIMULATE:
                    progress("Fechando…", 1, 2, g["name"])
                    quit_app(g["path"])
                    time.sleep(1.5)


def screen_purge():
    before = memory()
    if not confirm("Liberar o cache da memória?", [
            paint("O cache ocupa %s agora." % human(before["cached"]), WHITE),
            paint("O macOS já libera isso sozinho; ajuda mais fechar apps pesados.", GRAY),
            paint("Vai pedir a senha do Mac. Quem recebe é o macOS, não a Faxina.", GRAY)]):
        return
    if SIMULATE:
        return message("Simulação", [paint("Nada foi feito.", WHITE)])
    fd = sys.stdin.fileno()
    current = termios.tcgetattr(fd)
    termios.tcsetattr(fd, termios.TCSADRAIN, SCREEN.old)
    sys.stdout.write("\x1b[2J\x1b[H\x1b[?25h\n  Digite a senha do seu Mac (ela não aparece na tela):\n\n")
    sys.stdout.flush()
    try:
        ok = subprocess.call(["/usr/bin/sudo", "/usr/sbin/purge"]) == 0
    except KeyboardInterrupt:
        ok = False
    termios.tcsetattr(fd, termios.TCSADRAIN, current)
    sys.stdout.write("\x1b[?25l")
    if ok:
        after = memory()
        record("Cache da memória liberado")
        message("Prontinho", [paint("Cache da memória: %s → %s" % (human(before["cached"]), human(after["cached"])), WHITE)])
    else:
        message("Não foi feito", [paint("A senha não foi aceita ou você cancelou.", WHITE)], YELLOW)


def file_row(f, on=False):
    age = "hoje" if f["days"] < 1 else "há %d dias" % f["days"] if f["days"] < 365 else "há %d ano(s)" % (f["days"] // 365)
    return (paint(fit(human(f["size"]), 9, True), size_color(f["size"]), True) + "  "
            + paint(fit(age, 13), DARK if not on else GRAY) + paint(fit_path(f["path"], cols() - 38), WHITE if on else GRAY, on))


def screen_files():
    files = big_files()
    if not files:
        return message("Arquivos grandes", [paint("Nenhum arquivo com mais de 200 MB nas suas pastas.", WHITE)])
    top = ["  " + paint("%d arquivos com mais de 200 MB somam " % len(files), GRAY)
           + paint(human(sum(f["size"] for f in files)), PINK, True), ""]
    marked = set()
    while True:
        k, i, marked = pick("Arquivos grandes", files, file_row, top, True, marked, "F ver no Finder   Enter Lixeira", "f")
        if k == "q":
            return
        if k == "f":
            run(["/usr/bin/open", "-R", files[i]["path"]])
            continue
        if not marked:
            continue
        chosen = [files[n] for n in sorted(marked)]
        lines = [file_row(f) for f in chosen[:10]] + ([paint("e mais %d" % (len(chosen) - 10), GRAY)] if len(chosen) > 10 else [])
        if not confirm("Mandar %d arquivo(s) para a Lixeira?" % len(chosen), lines):
            continue
        moved = [f for f in chosen if to_trash(f["path"])]
        for f in moved:
            record("Arquivo para a Lixeira: " + clean(f["path"]))
        out = [paint("%d de %d na Lixeira (%s)." % (len(moved), len(chosen), human(sum(f["size"] for f in moved))), WHITE)]
        if SIMULATE:
            out = [paint("Simulação: nada foi movido.", WHITE)]
        return message("Prontinho", out)


def screen_folders():
    here, blocked = HOME, {os.path.join(LIB, n) for n in ("Containers", "Group Containers", "Mobile Documents")}
    while True:
        paths = [p for p in listdir(here) if not os.path.islink(p) and p not in blocked]
        # du na própria Library abriria pedidos de permissão: soma só o que é permitido
        parts = {p: ([q for q in listdir(p) if q not in blocked and not os.path.islink(q)] if p == LIB else [p]) for p in paths}
        sizes = measure([q for qs in parts.values() for q in qs], "Medindo as pastas…")
        items = sorted(({"path": p, "size": sum(sizes.get(q, 0) for q in qs), "dir": os.path.isdir(p)}
                        for p, qs in parts.items()), key=lambda x: -x["size"])
        if not items:
            message("Pasta vazia", [paint("Não há nada aqui, ou o macOS não deixou ler.", WHITE)], YELLOW)
            if here == HOME:
                return
            here = os.path.dirname(here)
            continue
        total = sum(x["size"] for x in items)

        def row(x, on):
            return (paint(fit(os.path.basename(x["path"]) + ("/" if x["dir"] else ""), 34), WHITE if on else GRAY, on) + " "
                    + bar(x["size"] / max(1, items[0]["size"]), max(8, cols() - 58), VIOLET, CYAN)
                    + paint(fit(human(x["size"]), 10, True), size_color(x["size"]), True))
        top = ["  " + paint(fit_path(here, cols() - 20).rstrip() + "  ", GRAY) + paint(human(total), PINK, True), ""]
        k, i, _ = pick("Raio-X das pastas", items, row, top, hint="Enter abrir   F ver no Finder", keys="f")
        if k == "f":
            run(["/usr/bin/open", "-R", items[i]["path"]])
        elif k == "enter" and items[i]["dir"]:
            here = items[i]["path"]
        elif k == "q":
            if here == HOME:
                return
            here = os.path.dirname(here)


def finder(script, timeout=20):
    return "" if FAKE_HOME else run(["/usr/bin/osascript", "-e", 'tell application "Finder" to ' + script], timeout).strip()


def screen_trash():
    title = "Esvaziar Lixeira"
    progress("Olhando a Lixeira…", 1, 3, "O macOS pode pedir permissão para o Finder")
    blocked = os.path.isdir(TRASH) and locked(TRASH)  # sem Acesso Total ao Disco, só o Finder enxerga
    items = [] if blocked else [p for p in listdir(TRASH) if os.path.basename(p) != ".DS_Store"]
    cat = Category("Lixeira", "", None)
    if blocked:
        answer = finder("count items of trash")
        if not answer.isdigit():
            return message("Não consegui ver a Lixeira", [
                paint("Permita o Terminal controlar o Finder em:", WHITE),
                paint("Ajustes > Privacidade e Segurança > Automação", GRAY)], YELLOW)
        count = int(answer)
    else:
        count, cat.paths = len(items), items
        cat.sizes = measure(items, "Medindo a Lixeira…")
    if not count:
        return message(title, [paint("A Lixeira já está vazia.", WHITE)])
    amount = paint(" (%s)" % human(cat.total), PINK, True) if items else ""
    lines = [paint("%d ite%s na Lixeira" % (count, "m" if count == 1 else "ns"), WHITE, True) + amount]
    if items:
        big = sorted(items, key=lambda p: -cat.sizes.get(p, 0))
        lines += [paint(fit(human(cat.sizes.get(p, 0)), 10, True), size_color(cat.sizes.get(p, 0))) + "  "
                  + paint(fit(os.path.basename(p), cols() - 24), GRAY) for p in big[:8]]
        lines += [paint("e mais %d" % (count - 8), GRAY)] if count > 8 else []
    lines += ["", paint("Apaga TUDO de vez, inclusive o que já estava lá. Não tem volta.", RED, True)]
    if not confirm("Esvaziar a Lixeira?", lines, RED):
        return
    before = disk()[2]
    if items:
        live = Live("Esvaziando a Lixeira", [cat], cat.total, {id(cat): cat.total}, True)

        def tick(size, name):
            live.add(cat, size, size, name)
            live.show()
        for p in items:
            remove(p, tick)
        left = [] if SIMULATE else [p for p in items if os.path.lexists(p)]
        if not left:
            live.finish()
        freed = live.bytes
    else:
        left, freed = [], 0
    if not SIMULATE and not FAKE_HOME and (blocked or left):
        job = subprocess.Popen(["/usr/bin/osascript", "-e", "with timeout of 1800 seconds", "-e",
                                'tell application "Finder" to empty trash', "-e", "end timeout"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        start = time.time()
        while job.poll() is None:  # o Finder não informa a %, então a tela mostra só que está trabalhando
            spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(time.time() * 10) % 10]
            draw(header("Esvaziando a Lixeira") + [
                "  " + paint(spin, PINK, True) + "  " + paint("O Finder está esvaziando… %ds" % (time.time() - start), WHITE),
                "     " + paint("Se ele abrir um aviso, confirme por lá.", GRAY)])
            time.sleep(.1)
        if blocked:
            answer = finder("count items of trash")
            left = [None] * (int(answer) if answer.isdigit() else count)
            freed = max(0, disk()[2] - before)
        else:
            left = [p for p in items if os.path.lexists(p)]
            freed = cat.total - sum(du(p) for p in left)
    if SIMULATE:
        return message("Prontinho", [paint("Simulação: nada foi apagado.", WHITE)])
    record("Lixeira esvaziada: %d itens, %s" % (count - len(left), human(freed)))
    if left:
        return message("Quase", [paint("Ainda há %d itens na Lixeira: em uso, protegidos ou cancelados." % len(left), WHITE)], YELLOW)
    message("Prontinho", [paint("Lixeira vazia! ", WHITE) + paint("%s liberados" % human(freed), GREEN, True)
                          + (paint(" (aproximado)", GRAY) if blocked else "")])


def screen_startup():
    items = []
    for base, who in ((os.path.join(LIB, "LaunchAgents"), "seu usuário"), ("/Library/LaunchAgents", "todos"),
                      ("/Library/LaunchDaemons", "sistema")):
        items += [{"path": p, "name": os.path.basename(p)[:-6], "who": who} for p in listdir(base) if p.endswith(".plist")]
    if not items:
        return message("Início automático", [paint("Nada de terceiros inicia com o Mac.", WHITE)])
    while True:
        k, i, _ = pick("O que inicia com o Mac", items,
                       lambda x, on: paint(fit(x["name"], cols() - 32), WHITE if on else GRAY, on) + paint(x["who"], VIOLET),
                       hint="F ver no Finder   A abrir Ajustes", keys="fa")
        if k == "q":
            return
        if k == "f":
            run(["/usr/bin/open", "-R", items[i]["path"]])
        elif k == "a":
            run(["/usr/bin/open", "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"])


def screen_history():
    try:
        with open(HISTORY, encoding="utf-8") as f:
            lines = f.read().splitlines()[-(rows() - 12):]
    except OSError:
        lines = []
    message("Histórico", [paint(fit(l, cols() - 8), WHITE) for l in lines] or [paint("Nenhuma limpeza feita ainda.", WHITE)], VIOLET)


MENU = [
    ("Limpeza de arquivos", "caches, logs e instaladores antigos", screen_clean),
    ("Apps mais pesados", "veja quem ocupa mais e apague por completo", screen_apps),
    ("Uso da memória", "quem mais usa RAM, com opção de fechar", screen_memory),
    ("Liberar cache da memória", "comando purge do macOS, pede senha", screen_purge),
    ("Arquivos grandes", "tudo acima de 200 MB nas suas pastas", screen_files),
    ("Raio-X das pastas", "navegue e veja onde está o espaço", screen_folders),
    ("Início automático", "programas que abrem com o Mac", screen_startup),
    ("Histórico", "o que a Faxina já fez", screen_history),
    ("Esvaziar Lixeira", "libera de vez o espaço, sem volta", screen_trash),
]


def home():
    pos = 0
    while True:
        lines = ["", *("  " + gradient(l) for l in LOGO),
                 "  " + paint("limpeza e otimização do seu Mac   v" + VERSION, GRAY) + (paint("   MODO SIMULAÇÃO", YELLOW, True) if SIMULATE else ""), ""]
        lines += panel()
        body = []
        for i, (name, desc, _) in enumerate(MENU):
            on = i == pos
            body.append((paint("❯ ", PINK, True) if on else "  ") + paint("%d  " % (i + 1), CYAN, True)
                        + (gradient(fit(name, 27)) if on else paint(fit(name, 27), WHITE)) + paint(fit(desc, cols() - 42), GRAY))
        draw(lines + box("O que vamos fazer?", body) + ["  " + paint("↑↓ mover   Enter abrir   1-%d atalho   Q sair" % len(MENU), GRAY)])
        k = key(3)
        if k == "up":
            pos = (pos - 1) % len(MENU)
        elif k == "down":
            pos = (pos + 1) % len(MENU)
        elif k == "q":
            return
        elif k == "enter" or (k and k.isdigit() and 1 <= int(k) <= len(MENU)):
            pos = pos if k == "enter" else int(k) - 1
            MENU[pos][2]()


def report():
    print("\n".join(["", *("  " + gradient(l) for l in LOGO), ""] + panel()))
    apps, mem, cats = heavy_apps()[:12], heavy_memory()[:8], scan()
    if apps:
        print("\n".join(box("Apps que mais ocupam espaço", [app_row(a, apps[0]["app"] + apps[0]["data"]) for a in apps], PINK)))
    print("\n".join(box("Quem mais usa memória (aproximado)", [mem_row(g, mem[0]["rss"]) for g in mem], VIOLET)))
    print("\n".join(box("Pode ser limpo: " + human(sum(c.total for c in cats)), [cat_row(c) for c in cats], GREEN)))


INTERACTIVE = False
SCREEN = None


def main():
    global INTERACTIVE, SCREEN
    if sys.platform != "darwin":
        sys.exit("Este programa é só para macOS.")
    if "-h" in sys.argv or "--help" in sys.argv:
        return print(__doc__)
    if "--versao" in sys.argv:
        return print("Faxina Mac " + VERSION)
    if "--relatorio" in sys.argv:
        return report()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("Abra em um terminal, ou use --relatorio.")
    INTERACTIVE = True
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        with Screen() as SCREEN:
            home()
    except KeyboardInterrupt:
        pass
    print("\n  " + gradient("Até a próxima faxina ✦") + "\n")


if __name__ == "__main__":
    main()
