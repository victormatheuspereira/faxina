#!/usr/bin/env python3
"""FaxinaWin: limpeza e otimização do Windows 10 e 11, direto no terminal.

Uso:
  python faxina_win.py              abre o app interativo
  python faxina_win.py --simular    abre o app sem apagar nada de verdade
  python faxina_win.py --relatorio  só imprime um relatório (não apaga nada)
  python faxina_win.py --versao     mostra a versão

Regras de segurança:
  - nada é apagado sem uma confirmação sua na tela;
  - caches de programas abertos são ignorados;
  - senhas, cookies, logins, documentos e projetos nunca entram na limpeza;
  - programas saem pelo desinstalador oficial, e as sobras vão para a Lixeira;
  - o Registro do Windows só é lido, nunca alterado.
"""
import ctypes
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
    import winreg
    from ctypes import wintypes

FAKE_HOME = os.environ.get("FAXINA_HOME")  # usado só pelos testes


def place(variable, *fallback):
    """Pasta do Windows vinda do ambiente, ou a equivalente dentro da casa fictícia dos testes."""
    value = None if FAKE_HOME else os.environ.get(variable)
    return os.path.realpath(value or os.path.join(HOME, *fallback))


HOME = os.path.realpath(FAKE_HOME or os.path.expanduser("~"))
ROAMING = place("APPDATA", "AppData", "Roaming")
LOCAL = place("LOCALAPPDATA", "AppData", "Local")
LOCALLOW = os.path.join(HOME, "AppData", "LocalLow")
TEMP = place("TEMP", "AppData", "Local", "Temp")
PROGRAMDATA = place("PROGRAMDATA", "ProgramData")
WINDIR = place("SYSTEMROOT", "Windows")
WINTEMP = os.path.join(WINDIR, "Temp")
DRIVE = os.path.splitdrive(WINDIR)[0] + os.sep if WINDOWS else "/"
HISTORY = os.path.join(LOCAL, "FaxinaWin", "historico.log")
SIMULATE = "--simular" in sys.argv
VERSION = "1.0.0"
DAY = 86400

# ───────────────────────────── aparência ─────────────────────────────
TRUECOLOR = True  # Windows 10 (1703) em diante
SPIN = "|/-\\"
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
    """Barra com avanço fino (meio bloco) e um brilho que passa por ela."""
    halves = int(min(1, max(0, ratio)) * size * 2)
    full, rest = divmod(halves, 2)
    glow = (now * 45) % (size + 20) - 10
    out = "".join(fg(mix(mix(PINK, CYAN, i / max(1, size - 1)), (255, 255, 255), max(0, 1 - abs(i - glow) / 5) * .6)) + "█"
                  for i in range(full))
    if full < size and rest:
        out += fg(mix(PINK, CYAN, full / size)) + "▌"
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
    out = ["  " + fg(color) + "┌─ " + RESET + paint(title, WHITE, True) + " "
           + fg(color) + "─" * max(0, w - width(title) - 5) + "┐" + RESET]
    for line in lines:
        line = clip(line, w - 3)
        out.append("  " + fg(color) + "│" + RESET + " " + line
                   + " " * max(0, w - 3 - width(line)) + fg(color) + "│" + RESET)
    out.append("  " + fg(color) + "└" + "─" * (w - 2) + "┘" + RESET)
    return out


def header(subtitle):
    tag = paint("  MODO SIMULAÇÃO", YELLOW, True) if SIMULATE else ""
    return ["", "  " + gradient("♦ F A X I N A   W I N ♦") + tag,
            "  " + paint(subtitle, GRAY), ""]


LOGO = ["█▀▀ ▄▀█ ▀▄▀ █ █▄ █ ▄▀█   █ █ █ █ █▄ █",
        "█▀  █▀█ █ █ █ █ ▀█ █▀█   ▀▄▀▄▀ █ █ ▀█"]


if WINDOWS:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.K32EmptyWorkingSet.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "commit_total", "commit_free", "vtotal", "vfree", "extra")]

    class ProcessEntry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                    ("parent", wintypes.DWORD), ("priority", ctypes.c_long), ("flags", wintypes.DWORD),
                    ("exe", ctypes.c_wchar * 260)]

    class MemoryCounters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("peak", "working", "a", "b", "c", "d", "pagefile", "peakfile")]

    class FileOperation(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("source", wintypes.LPCWSTR),
                    ("target", wintypes.LPCWSTR), ("flags", ctypes.c_ushort), ("aborted", wintypes.BOOL),
                    ("mappings", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]

    class BinInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("bytes", ctypes.c_longlong), ("items", ctypes.c_longlong)]

    class ExecuteInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("mask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("verb", wintypes.LPCWSTR), ("file", wintypes.LPCWSTR), ("params", wintypes.LPCWSTR),
                    ("folder", wintypes.LPCWSTR), ("show", ctypes.c_int), ("instance", wintypes.HINSTANCE),
                    ("idlist", ctypes.c_void_p), ("klass", wintypes.LPCWSTR), ("hkey", wintypes.HKEY),
                    ("hotkey", wintypes.DWORD), ("icon", wintypes.HANDLE), ("process", wintypes.HANDLE)]

    kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD]




# ───────────────────────────── terminal ──────────────────────────────
class Screen:
    def __enter__(self):
        sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[2J")
        sys.stdout.flush()
        return self

    def __exit__(self, *_):
        sys.stdout.write(RESET + "\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()


def prepare_console():
    """Liga cores, UTF-8 e o modo de tela do terminal do Windows."""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if WINDOWS:
        kernel32.SetConsoleOutputCP(65001)
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        out, mode = wintypes.HANDLE(kernel32.GetStdHandle(-11)), wintypes.DWORD()
        if kernel32.GetConsoleMode(out, ctypes.byref(mode)):
            kernel32.SetConsoleMode(out, mode.value | 4)
        kernel32.SetConsoleTitleW("Faxina Win")


def draw(lines):
    wide, limit = shutil.get_terminal_size((96, 32))
    limit -= 1
    sys.stdout.write("\x1b[H" + "".join(clip(l, wide) + RESET + "\x1b[K\n" for l in lines[:limit]) + "\x1b[J")
    sys.stdout.flush()


def key(timeout=None):
    """Lê uma tecla. Devolve None se o tempo acabar."""
    end = None if timeout is None else time.time() + timeout
    while not msvcrt.kbhit():
        if end is not None and time.time() >= end:
            return None
        time.sleep(.015)
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        return {"H": "up", "P": "down", "I": "pgup", "Q": "pgdn", "M": "enter", "K": "esc"}.get(msvcrt.getwch(), "")
    if ch == "\x03":
        raise KeyboardInterrupt
    return {"\r": "enter", "\n": "enter", "\x1b": "esc", "\x08": "esc"}.get(ch, ch.lower())


def flush_keys():
    while msvcrt.kbhit():
        msvcrt.getwch()


def progress(title, done, total, detail=""):
    spin = SPIN[int(time.time() * 10) % len(SPIN)]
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
                mark = paint("● ", GREEN, True) if i in marked else paint("○ ", DARK)
            body.append((paint("► ", PINK, True) if on else "  ") + mark + render(items[i], on))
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
def same(path):
    return os.path.normcase(path)


def under(path, root):
    return same(path).startswith(same(root).rstrip(os.sep) + os.sep)


def link_stat(st):
    """Links simbólicos e junções do Windows: nunca entramos neles."""
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) in (0xA000000C, 0xA0000003)


def is_link(path):
    try:
        return link_stat(os.lstat(path))
    except OSError:
        return False


def entries(path):
    """Itens de uma pasta como (caminho, stat), já sem links."""
    out = []
    try:
        with os.scandir(path) as found:
            for e in found:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if not link_stat(st):
                    out.append((e.path, st))
    except OSError:
        pass
    return out


def listdir(path):
    return sorted(p for p, _ in entries(path))


def folders(path):
    return sorted(p for p, st in entries(path) if stat.S_ISDIR(st.st_mode))


def real_size(st):
    # arquivos que só existem na nuvem (OneDrive) não ocupam o disco
    return 0 if getattr(st, "st_file_attributes", 0) & 0x441000 else st.st_size


def du(path):
    """Tamanho de um arquivo ou pasta, sem seguir links."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if link_stat(st):
        return 0
    if not stat.S_ISDIR(st.st_mode):
        return real_size(st)
    total, todo = 0, [path]
    while todo:
        for p, st in entries(todo.pop()):
            if stat.S_ISDIR(st.st_mode):
                todo.append(p)
            else:
                total += real_size(st)
    return total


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


def disk():
    d = shutil.disk_usage(DRIVE)
    return d.total, d.used, d.free


def memory():
    if not WINDOWS:
        return {"total": 16e9, "used": 8e9, "free": 8e9, "commit": 9e9}
    m = MemoryStatus()
    m.size = ctypes.sizeof(m)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return {"total": m.total, "used": m.total - m.free, "free": m.free, "commit": m.commit_total - m.commit_free}


def processes():
    """Lista de (pid, pid do pai, memória, caminho do programa)."""
    out = []
    if not WINDOWS:
        return out
    snap = kernel32.CreateToolhelp32Snapshot(2, 0)
    entry = ProcessEntry()
    entry.size = ctypes.sizeof(entry)
    more = kernel32.Process32FirstW(snap, ctypes.byref(entry))
    while more:
        path, rss = entry.exe, 0
        handle = kernel32.OpenProcess(0x1000, False, entry.pid) if entry.pid else None
        if handle:
            text, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            if kernel32.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size)):
                path = text.value
            info = MemoryCounters()
            info.size = ctypes.sizeof(info)
            if kernel32.K32GetProcessMemoryInfo(handle, ctypes.byref(info), info.size):
                rss = info.working
            kernel32.CloseHandle(handle)
        out.append((entry.pid, entry.parent, rss, path))
        more = kernel32.Process32NextW(snap, ctypes.byref(entry))
    kernel32.CloseHandle(snap)
    return out


def stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def running_names():
    return {stem(p[3]).lower() for p in processes()}


def is_running(name, names):
    plain = re.sub(r"[^a-z0-9]", "", name.lower())
    return any(re.sub(r"[^a-z0-9]", "", n).startswith(plain) for n in names) if plain else True


def own_family():
    """Processos dos quais a Faxina depende (o terminal onde ela roda)."""
    procs, mine, pid = {p[0]: p for p in processes()}, [], os.getpid()
    while pid and pid in procs and procs[pid] not in mine:
        mine.append(procs[pid])
        pid = procs[pid][1]
    return mine


def reveal(path):
    if WINDOWS and not FAKE_HOME:
        subprocess.Popen('explorer /select,"%s"' % path)


# ───────────────────────────── limpeza ───────────────────────────────
WEB_CACHE = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
             "ShaderCache", "GrShaderCache", "GraphiteDawnCache")
MEDIA_CACHE = ("Media Cache Files", "Media Cache", "Peak Files", "Analyzer Cache Files")
FONT_CACHE = ("CT Font Cache", "FontFeatureCache")
PREVIEWS = ("Adobe Premiere Pro Video Previews", "Adobe Premiere Pro Audio Previews")
VIDEO = ("adobe premiere", "afterfx", "aerender", "adobe media encoder", "adobe audition", "adobe prelude", "dynamiclink")
BROWSERS = [(("Google", "Chrome", "User Data"), "chrome"), (("Microsoft", "Edge", "User Data"), "msedge"),
            (("BraveSoftware", "Brave-Browser", "User Data"), "brave"), (("Vivaldi", "User Data"), "vivaldi"),
            (("Opera Software", "Opera Stable"), "opera"), (("Opera Software", "Opera GX Stable"), "opera")]
DEV_CACHE = [os.path.join(LOCAL, "npm-cache", "_cacache"), os.path.join(LOCAL, "pip", "Cache"),
             os.path.join(LOCAL, "Yarn", "Cache"), os.path.join(LOCAL, "NuGet", "v3-cache"),
             os.path.join(HOME, ".gradle", "caches")]
GPU_CACHE = [os.path.join(LOCAL, "D3DSCache"), os.path.join(LOCAL, "NVIDIA", "DXCache"),
             os.path.join(LOCAL, "NVIDIA", "GLCache"), os.path.join(LOCAL, "AMD", "DxCache"),
             os.path.join(LOCAL, "AMD", "DxcCache")]
WER = os.path.join("Microsoft", "Windows", "WER")
REPORTS = [os.path.join(LOCAL, "CrashDumps")] + [os.path.join(base, WER, n) for base in (LOCAL, PROGRAMDATA)
                                                 for n in ("ReportArchive", "ReportQueue")]


class Category:
    def __init__(self, name, why, finder, on=True, trash=False):
        self.name, self.why, self.finder, self.on, self.trash = name, why, finder, on, trash
        self.paths, self.sizes = [], {}

    @property
    def total(self):
        return sum(self.sizes.values())


def existing(paths):
    return [p for p in paths if os.path.isdir(p) and not is_link(p)]


def adobe_open(names, *programs):
    return any(n.startswith(programs) for n in names)


def old_files(root, days=3):
    """Arquivos temporários parados há dias. Conta também a data de criação, por causa dos instaladores."""
    limit, found, todo = time.time() - days * DAY, [], [root]
    while todo:
        for p, st in entries(todo.pop()):
            if stat.S_ISDIR(st.st_mode):
                todo.append(p)
            elif max(st.st_mtime, st.st_ctime if WINDOWS else 0) < limit:
                found.append(p)
    return found


def find_temp(names):
    adobe = adobe_open(names, *VIDEO) or adobe_open(names, "photoshop")
    return [p for p in old_files(TEMP) if not (adobe and ("adobe" in p.lower() or "photoshop" in p.lower()))]


def find_windows_temp(names):
    return old_files(WINTEMP)


def find_browsers(names):
    found = []
    for parts, exe in BROWSERS:
        root = os.path.join(LOCAL, *parts)
        if exe in names or not os.path.isdir(root):
            continue
        for profile in [root] + [p for p in folders(root) if os.path.basename(p) == "Default"
                                 or os.path.basename(p).startswith("Profile ")]:
            found += [os.path.join(profile, c) for c in WEB_CACHE]
    if "firefox" not in names:
        found += [os.path.join(p, "cache2") for p in folders(os.path.join(LOCAL, "Mozilla", "Firefox", "Profiles"))]
    return existing(found)


def find_web_caches(names):
    return existing(os.path.join(app, c) for app in folders(ROAMING)
                    if not os.path.basename(app).lower().startswith("claude") and not is_running(os.path.basename(app), names)
                    for c in WEB_CACHE)


def find_adobe_video(names):
    if adobe_open(names, *VIDEO):
        return []
    found = [os.path.join(ROAMING, "Adobe", "Common", n) for n in MEDIA_CACHE]
    for base in (os.path.join(LOCAL, "Adobe", "After Effects"), os.path.join(TEMP, "Adobe", "After Effects")):
        for version in folders(base):
            found += [p for p in folders(version) if "disk cache" in os.path.basename(p).lower()]
    return existing(found)


def find_adobe_design(names):
    if adobe_open(names, "photoshop", "adobe bridge"):
        return []
    found = existing(os.path.join(app, n) for app in folders(os.path.join(ROAMING, "Adobe")) for n in FONT_CACHE
                     if os.path.basename(app).startswith(("Adobe Photoshop", "Bridge")))
    found += [p for p in listdir(TEMP) if os.path.basename(p).startswith("Photoshop Temp") and os.path.isfile(p)]
    return found


def find_gpu(names):
    return existing(GPU_CACHE)


def find_dev(names):
    return existing(DEV_CACHE)


def find_reports(names):
    return existing(REPORTS)


def find_installers(names):
    limit, found = time.time() - 30 * DAY, []
    for p, st in entries(os.path.join(HOME, "Downloads")):
        name = os.path.basename(p).lower()
        if stat.S_ISREG(st.st_mode) and max(st.st_mtime, st.st_ctime if WINDOWS else 0) < limit and (
                name.endswith((".msi", ".iso")) or name.endswith(".exe") and re.search("setup|install", name)):
            found.append(p)
    return found


def find_previews(names):
    if adobe_open(names, *VIDEO):
        return []
    found, todo = [], [(os.path.join(HOME, n), 0) for n in ("Desktop", "Documents", "Videos")]
    while todo:
        base, depth = todo.pop()
        for p in folders(base):
            name = os.path.basename(p)
            if name in PREVIEWS:
                found.append(p)
            elif depth < 6 and name != "node_modules" and not name.startswith("."):
                todo.append((p, depth + 1))
    return found


def categories():
    return [
        Category("Temporários do usuário", "Parados há mais de 3 dias", find_temp),
        Category("Temporários do Windows", "Parados há mais de 3 dias; alguns pedem administrador", find_windows_temp),
        Category("Cache dos navegadores", "Não mexe em logins, senhas nem cookies", find_browsers),
        Category("Cache web dos programas", "Discord, VS Code e parecidos recriam", find_web_caches),
        Category("Adobe: cache de vídeo", "Premiere, After Effects e Media Encoder recriam", find_adobe_video),
        Category("Adobe: Photoshop e Bridge", "Cache de fontes e arquivos temporários", find_adobe_design),
        Category("Cache da placa de vídeo", "Jogos recriam na próxima abertura", find_gpu),
        Category("Cache de programação", "npm, pip, Yarn, NuGet e Gradle", find_dev),
        Category("Relatórios de erro", "Registros de travamentos antigos", find_reports),
        Category("Instaladores antigos", "Downloads com mais de 30 dias → Lixeira", find_installers, False, True),
        Category("Adobe: prévias de render", "Terá de renderizar de novo no Premiere → Lixeira", find_previews, False, True),
    ]


def scan():
    names, cats = running_names(), categories()
    seen = set()
    for c in cats:
        c.paths = c.finder(names)
    special = {p for c in cats if c.finder in (find_adobe_video, find_adobe_design) for p in c.paths}
    for c in cats:  # o que a Adobe guarda no Temp aparece só na categoria da Adobe
        if c.finder is find_temp:
            c.paths = [p for p in c.paths if p not in special and not any(under(p, q) for q in special)]
        c.paths = [p for p in c.paths if not (p in seen or seen.add(p))]
    owner = {p: c for c in cats for p in c.paths}
    live = Live("Procurando o que pode ser limpo", cats, len(owner), {id(c): len(c.paths) for c in cats})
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
    """Última trava: só apaga dentro das pastas de cache e temporários conhecidas."""
    if is_link(path):
        return False
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    if under(real, TEMP) or under(real, WINTEMP):
        return True
    if same(real) in {same(p) for p in DEV_CACHE + GPU_CACHE + REPORTS}:
        return True
    parent, name = os.path.dirname(real), os.path.basename(real)
    adobe = os.path.join(ROAMING, "Adobe")
    if same(parent) == same(os.path.join(adobe, "Common")):
        return name in MEDIA_CACHE
    if same(os.path.dirname(parent)) == same(adobe):
        return name in FONT_CACHE and os.path.basename(parent).startswith(("Adobe Photoshop", "Bridge"))
    if under(real, os.path.join(LOCAL, "Adobe", "After Effects")):
        return "disk cache" in name.lower()
    if name == "cache2":
        return same(os.path.dirname(parent)) == same(os.path.join(LOCAL, "Mozilla", "Firefox", "Profiles"))
    if name in WEB_CACHE:
        roots = [os.path.join(LOCAL, *parts) for parts, _ in BROWSERS]
        return same(os.path.dirname(parent)) == same(ROAMING) or any(
            same(r) in (same(parent), same(os.path.dirname(parent))) for r in roots)
    return False


def remove(path, tick=lambda size, name: None):
    """Apaga um cache arquivo por arquivo. Devolve quantos itens não saíram."""
    if not allowed(path):
        return 1
    failed = 0

    def drop(item, action):
        try:
            action(item)
        except PermissionError:  # arquivo somente leitura
            os.chmod(item, stat.S_IWRITE | stat.S_IREAD)
            action(item)

    def clear(folder):
        nonlocal failed
        try:
            with os.scandir(folder) as found:
                items = [(e.path, e.stat(follow_symlinks=False)) for e in found]
        except OSError:
            failed += 1
            return
        for p, st in items:
            if stat.S_ISDIR(st.st_mode) and not link_stat(st):
                clear(p)
            else:
                erase(p, st)
        if not SIMULATE:
            try:
                drop(folder, os.rmdir)
            except OSError:
                pass

    def erase(p, st):
        nonlocal failed
        try:
            if not SIMULATE:
                # uma junção é removida como atalho, sem tocar no destino
                drop(p, os.rmdir if link_stat(st) and os.path.isdir(p) else os.unlink)
            tick(0 if link_stat(st) else real_size(st), p)
        except FileNotFoundError:
            pass
        except OSError:
            failed += 1

    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if stat.S_ISDIR(st.st_mode):
        clear(path)
    else:
        erase(path, st)
    return failed


def to_trash(path):
    """Manda para a Lixeira. Se não couber nela, o próprio Windows avisa antes de apagar."""
    if SIMULATE:
        return True
    if FAKE_HOME:
        target = os.path.join(HOME, "Lixeira")
        os.makedirs(target, exist_ok=True)
        shutil.move(path, os.path.join(target, "%d-%s" % (time.time_ns(), os.path.basename(path))))
    else:
        # FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI | FOF_WANTNUKEWARNING
        op = FileOperation(None, 3, os.path.abspath(path) + "\0", None, 0x4 | 0x10 | 0x40 | 0x400 | 0x4000, False, None, None)
        shell32.SHFileOperationW(ctypes.byref(op))
    return not os.path.lexists(path)


def trash_info():
    """(bytes, itens) na Lixeira de todos os discos."""
    if not WINDOWS or FAKE_HOME:
        items = listdir(os.path.join(HOME, "Lixeira"))
        return sum(du(p) for p in items), len(items)
    info = BinInfo()
    info.size = ctypes.sizeof(info)
    shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    return info.bytes, info.items


def empty_trash():
    if FAKE_HOME:
        shutil.rmtree(os.path.join(HOME, "Lixeira"), ignore_errors=True)
    elif WINDOWS:
        shell32.SHEmptyRecycleBinW(None, None, 7)  # sem confirmação, janela ou som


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
        spin = SPIN[int(now * 10) % len(SPIN)]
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
            icon = paint("√", GREEN, True) if ended else paint(spin, PINK, True) if done or c is self.now else paint("·", DARK)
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
    live = Live("Limpando seu PC", cats, sum(c.total for c in cats), {id(c): c.total for c in cats}, True)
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


# ───────────────────────────── programas ─────────────────────────────
GENERIC = {"adobe", "google", "microsoft", "windows", "app", "apps", "application", "bin", "current", "program", "programs",
           "program files", "program files (x86)", "common", "common files", "data", "temp", "packages", "install", "installer",
           "setup", "uninstall", "unins000", "update", "updater", "launcher", "client", "helper", "game", "games", "electron",
           "python", "java", "x64", "x86", "win64", "win32", "local", "roaming", "users", "public", "desktop", "startup",
           "microsoft corporation", "steam", "steamapps", "nvidia", "nvidia corporation", "intel", "amd", "main", "icon", "msiexec"}
HIDDEN = re.compile(r"redistributable|\bdriver|webview2|\.net\b|^update for|^security update|\bsdk\b|\bruntime\b|vcredist", re.I)


def registry_apps():
    """Lê a lista de programas instalados. Só leitura."""
    out = []
    if not WINDOWS or FAKE_HOME:
        return out
    path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
                       (winreg.HKEY_CURRENT_USER, 0)):
        try:
            root = winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    name = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, name) as k:
                        values = {}
                        for n in range(winreg.QueryInfoKey(k)[1]):
                            label, value, _ = winreg.EnumValue(k, n)
                            values[label] = value
                except OSError:
                    continue
                values["key"] = (hive, path + "\\" + name, view)
                out.append(values)
    return out


def still_installed(app):
    if FAKE_HOME:
        return app["check"]()
    hive, path, view = app["key"]
    try:
        winreg.CloseKey(winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view))
        return True
    except OSError:
        return False


def safe_folder(path):
    """A pasta de instalação só vale se for mesmo de um programa, nunca uma pasta do sistema."""
    path = os.path.expandvars(str(path or "")).strip().strip('"').rstrip("\\/")
    if not path or not os.path.isabs(path) or not os.path.isdir(path) or is_link(path):
        return ""
    path = os.path.realpath(path)
    if FAKE_HOME and not under(path, HOME):
        return ""
    bases = [HOME, ROAMING, LOCAL, LOCALLOW, TEMP, PROGRAMDATA, WINDIR, os.path.join(LOCAL, "Programs")]
    bases += [os.environ[v] for v in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "CommonProgramFiles",
                                      "CommonProgramFiles(x86)", "PUBLIC") if v in os.environ]
    bases += [os.path.join(HOME, n) for n in ("Desktop", "Documents", "Downloads", "Videos", "Pictures", "Music", "OneDrive")]
    if under(path, WINDIR) or os.path.dirname(path) == path or any(same(path) == same(b) or under(b, path) for b in bases):
        return ""
    if os.path.basename(path).lower() in ("common files", "adobe", "google", "microsoft", "steamapps", "common"):
        return ""
    return path


def installed_apps():
    apps, seen = [], set()
    for v in registry_apps():
        name = str(v.get("DisplayName") or "").strip()
        command = str(v.get("UninstallString") or "").strip()
        if (not name or not command or v.get("SystemComponent") == 1 or v.get("ParentKeyName") or HIDDEN.search(name)
                or (name.lower(), str(v.get("DisplayVersion"))) in seen):
            continue
        seen.add((name.lower(), str(v.get("DisplayVersion"))))
        size = v.get("EstimatedSize")
        icon = os.path.expandvars(str(v.get("DisplayIcon") or "")).strip('"').split(",")[0].strip('"')
        apps.append({"name": name, "command": command, "folder": safe_folder(v.get("InstallLocation")), "icon": icon,
                     "publisher": str(v.get("Publisher") or ""), "version": str(v.get("DisplayVersion") or ""),
                     "estimate": size * 1024 if isinstance(size, int) and size > 0 else 0,
                     "key": v.get("key"), "check": v.get("check")})
    return apps


def identity(app):
    """Nomes de pasta que pertencem ao programa."""
    base = re.sub(r"\s*\(.*?\)", "", app["name"]).strip()
    base = re.sub(r"\s+(version\s+|v)?\d+(\.\d+)+.*$", "", base, flags=re.I).strip()
    names = {app["name"].lower(), base.lower()}
    if app["folder"]:
        names.add(os.path.basename(app["folder"]).lower())
    if app["icon"].lower().endswith(".exe"):
        names.add(stem(app["icon"]).lower())
    return {n for n in names if len(n) > 2 and n not in GENERIC}


def maker(app):
    return re.split(r"[\s,.]", app["publisher"].strip().lower())[0]


def leftovers(app, others):
    """Pastas e atalhos do programa, como lista de (grupo, caminho). Só nomes exatos e que nenhum outro programa usa."""
    names = identity(app) - {n for o in others if o is not app for n in identity(o)}
    brand = maker(app)
    if brand in ("", "microsoft", "the", "windows"):
        brand = ""
    inner = names | {n[len(brand) + 1:] for n in names if brand and n.startswith(brand + " ")}
    adobe = re.fullmatch(r"adobe (.+?) 20\d\d", app["name"].lower())
    major = app["version"].split(".")[0]
    data, cache, links = "Dados do programa", "Cache e dados", "Atalhos"
    found = []
    for group, base in ((data, ROAMING), (cache, LOCAL), (data, LOCALLOW), (data, PROGRAMDATA)):
        for p in folders(base):
            low = os.path.basename(p).lower()
            if low in names:
                found.append((group, p))
            elif brand and low == brand:
                for q in folders(p):
                    inside = os.path.basename(q).lower()
                    if inside in inner - GENERIC:
                        found.append((group, q))
                    elif adobe and inside == adobe.group(1) and major:
                        found += [(group, r) for r in folders(q) if os.path.basename(r).startswith(major + ".")]
    for base in (ROAMING, PROGRAMDATA):
        menu = os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs")
        found += [(links, p) for p in listdir(menu) if (stem(p) if p.lower().endswith(".lnk") else os.path.basename(p)).lower() in names]
    for desk in {os.path.join(HOME, "Desktop"), os.path.join(os.environ.get("PUBLIC", HOME), "Desktop") if not FAKE_HOME else HOME}:
        found += [(links, p) for p in listdir(desk) if p.lower().endswith(".lnk") and stem(p).lower() in names]
    if app["folder"]:
        found = [(g, p) for g, p in found if same(p) != same(app["folder"]) and not under(app["folder"], p)]
    # o CapCut guarda os projetos dentro da própria pasta de dados
    return [("Seus projetos" if os.path.basename(p).lower() == "capcut" and os.path.isdir(p) else g, p)
            for g, p in dict.fromkeys(found)]


def heavy_apps():
    apps = installed_apps()
    left = [leftovers(a, apps) for a in apps]
    sizes = measure(list(dict.fromkeys([a["folder"] for a in apps if a["folder"]] + [p for ps in left for _, p in ps])),
                    "Pesando seus programas…")
    for a, ps in zip(apps, left):
        a["app"] = sizes.get(a["folder"], 0) or a["estimate"]
        a["data"] = sum(sizes.get(p, 0) for _, p in ps)
    return sorted(apps, key=lambda a: -(a["app"] + a["data"]))


def split_command(command):
    """Separa o desinstalador dos argumentos, com ou sem aspas."""
    command = os.path.expandvars(command).strip()
    if command.startswith('"'):
        exe, _, args = command[1:].partition('"')
    else:
        found = re.match(r"(.+?\.(?:exe|cmd|bat))(?:\s+(.*))?$", command, re.I | re.S)
        exe, args = (found.group(1), found.group(2) or "") if found else (command, "")
    if stem(exe).lower() == "msiexec":
        args = re.sub(r"(?i)/i\s*(?=\{)", "/X", args)  # /I abriria o reparo em vez de remover
    return exe.strip(), args.strip()


def run_uninstaller(app):
    """Abre o desinstalador oficial e espera ele fechar. O Windows pede administrador se precisar."""
    if FAKE_HOME:
        app["uninstall"]()
        return True
    exe, args = split_command(app["command"])
    info = ExecuteInfo()
    info.size, info.mask, info.file, info.params, info.show = ctypes.sizeof(info), 0x40, exe, args, 1
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        return False
    if info.process:
        while kernel32.WaitForSingleObject(info.process, 100) == 0x102:
            wait_frame("O desinstalador de %s está aberto" % clean(app["name"]), "Siga os passos na janela dele.")
        kernel32.CloseHandle(info.process)
    return True


def wait_frame(title, detail):
    draw(header("Aguardando…") + ["  " + paint(SPIN[int(time.time() * 10) % len(SPIN)], PINK, True) + "  " + paint(title, WHITE),
                                  "     " + paint(detail, GRAY)])


def heavy_memory():
    family = {same(p[3]) for p in own_family()}
    groups = {}
    for pid, _, rss, path in processes():
        name = stem(path) or "Sistema"
        g = groups.setdefault(same(path), {"name": name, "path": path, "rss": 0, "count": 0, "pids": []})
        g["rss"] += rss
        g["count"] += 1
        g["pids"].append(pid)
    for g in groups.values():
        g["closable"] = os.path.isabs(g["path"]) and not under(g["path"], WINDIR) and same(g["path"]) not in family
    return sorted(groups.values(), key=lambda g: -g["rss"])


def close_pids(pids):
    """Pede para fechar, como clicar no X. Não força."""
    command = ["taskkill"]
    for pid in pids:
        command += ["/PID", str(pid)]
    subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def big_files(minimum=200 * 1024 * 1024):
    out, todo, start = [], [HOME], time.time()
    while todo:
        folder = todo.pop()
        if INTERACTIVE and int((time.time() - start) * 12) % 2:
            wait_frame("Procurando arquivos grandes…", fit_path(folder, cols() - 10))
        for p, st in entries(folder):
            name = os.path.basename(p)
            if stat.S_ISDIR(st.st_mode):
                if not name.startswith((".", "$")) and name not in ("AppData", "node_modules", "Lixeira"):
                    todo.append(p)
            elif real_size(st) >= minimum:
                out.append({"path": p, "size": real_size(st), "days": int((time.time() - st.st_mtime) / DAY)})
    return sorted(out, key=lambda f: -f["size"])


# ───────────────────────────── telas ─────────────────────────────────
def panel():
    total, used, free = disk()
    m = memory()
    size = max(14, cols() - 62)
    return box("Seu PC agora", [
        paint("Disco    ", WHITE, True) + level_bar(used / total, size) + paint(" %3d%%  " % (100 * used / total), WHITE, True)
        + paint("%s livres de %s" % (human(free), human(total)), GRAY),
        paint("Memória  ", WHITE, True) + level_bar(m["used"] / m["total"], size)
        + paint(" %3d%%  " % (100 * m["used"] / m["total"]), WHITE, True)
        + paint("%s em uso de %s" % (human(m["used"]), human(m["total"])), GRAY)], CYAN)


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
           + paint(". Caches de programas abertos ficaram de fora.", GRAY), ""]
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
        out.append(paint("%d itens ficaram: em uso ou protegidos pelo Windows" % failed, YELLOW))
    message("Prontinho", out)


def left_row(x, on=False):
    return (paint(fit(x["group"], 18), RED if x["group"] == "Seus projetos" else VIOLET)
            + paint(fit(human(x["size"]), 10, True), size_color(x["size"]), True) + "  "
            + paint(fit_path(x["path"], cols() - 43), WHITE if on else GRAY, on))


def screen_apps():
    apps = heavy_apps()
    if not apps:
        return message("Programas", [paint("Nenhum programa encontrado.", WHITE)])
    while apps:
        top = ["  " + paint("%d programas somam " % len(apps), GRAY)
               + paint(human(sum(a["app"] + a["data"] for a in apps)), PINK, True), ""]
        biggest = apps[0]["app"] + apps[0]["data"]
        k, i, _ = pick("Programas que mais ocupam espaço", apps, lambda a, on: app_row(a, biggest, on), top,
                       hint="Enter apagar   F ver a pasta", keys="f")
        if k == "q":
            return
        if k == "f":
            if apps[i]["folder"]:
                reveal(apps[i]["folder"])
        elif screen_uninstall(apps[i], apps) and not SIMULATE:
            apps.pop(i)


def screen_uninstall(app, apps):
    """Desinstala pelo caminho oficial e depois manda as sobras para a Lixeira."""
    name = clean(app["name"])
    if app["folder"] and any(under(p[3], app["folder"]) for p in own_family()):
        message("Esse não dá agora", [paint("A Faxina está rodando dentro deste programa.", WHITE)], YELLOW)
        return False
    found = leftovers(app, apps)
    sizes = measure([p for _, p in found], "Procurando tudo do %s…" % name)
    items = sorted(({"group": g, "path": p, "size": sizes.get(p, 0)} for g, p in found), key=lambda x: -x["size"])
    first = {"group": "Programa", "path": app["folder"] or name + " (desinstalador oficial)", "size": app["app"]}
    items = [first] + items
    marked = set(range(len(items)))
    while True:
        top = ["  " + paint("Encontrei ", GRAY) + paint("%d itens" % len(items), CYAN, True) + paint(", somando ", GRAY)
               + paint(human(sum(x["size"] for x in items)), PINK, True), ""]
        k, i, marked = pick("Apagar %s" % name, items, left_row, top, True, marked, "F ver a pasta   Enter apagar", "f")
        if k == "q":
            return False
        if k == "f":
            if os.path.lexists(items[i]["path"]):
                reveal(items[i]["path"])
            continue
        if 0 not in marked:
            message("Falta o programa", [paint("Deixe o primeiro item marcado: ele abre o desinstalador oficial.", WHITE)], YELLOW)
            continue
        extra = [items[n] for n in sorted(marked) if n]
        lines = [paint("1. Abre o desinstalador oficial do programa.", WHITE),
                 paint("2. Depois manda %d sobra(s) para a Lixeira (%s)." % (len(extra), human(sum(x["size"] for x in extra))), WHITE)]
        if any(x["group"] == "Seus projetos" for x in extra):
            lines.append(paint("ATENÇÃO: inclui os seus projetos do %s!" % name, RED, True))
        lines.append(paint("O programa em si não volta pela Lixeira; as sobras, sim.", GRAY))
        if confirm("Quer mesmo apagar %s?" % name, lines, RED):
            break
    if SIMULATE:
        message("Prontinho", [paint("Simulação: nada foi desinstalado nem movido.", WHITE)])
        return True
    if not run_uninstaller(app):
        message("Não consegui", [paint("O desinstalador não abriu ou foi cancelado. Não mexi em nada.", WHITE),
                                 paint("Tente em Configurações > Aplicativos.", GRAY)], RED)
        return False
    # muitos desinstaladores fecham e continuam em outra janela: espera sair da lista do Windows
    limit = time.time() + 15
    while still_installed(app):
        if time.time() > limit:
            if not confirm("O desinstalador já terminou?", [
                    paint("%s ainda aparece como instalado." % name, WHITE),
                    paint("Espere a janela dele acabar e aperte S. N cancela sem mexer nas sobras.", GRAY)]):
                return False
            limit = time.time() + 5
        wait_frame("Conferindo se %s saiu…" % name, "Se houver uma janela aberta, termine por lá.")
        time.sleep(.1)
    if app["folder"] and os.path.isdir(app["folder"]):
        extra.insert(0, {"group": "Programa", "path": app["folder"], "size": du(app["folder"])})
    return clean_leftovers(name, extra)


def clean_leftovers(name, extra):
    groups = {}
    for x in extra:
        c = groups.setdefault(x["group"], Category(x["group"], "", None, trash=True))
        c.paths.append(x["path"])
        c.sizes[x["path"]] = x["size"]
    cats, stuck = list(groups.values()), []
    live = Live("Apagando %s" % name, cats, sum(c.total + len(c.paths) for c in cats),
                {id(c): c.total + len(c.paths) for c in cats}, True)
    live.verb = "Já na Lixeira "
    for x in extra:
        live.now, live.name = groups[x["group"]], x["path"]
        live.show(True)
        if not os.path.lexists(x["path"]) or to_trash(x["path"]):
            live.add(groups[x["group"]], x["size"] + 1, x["size"], x["path"])
        else:
            stuck.append(x)
        live.show(True)
    if extra and not stuck:
        live.finish()
    record("Programa apagado: %s (%s de sobras na Lixeira)" % (name, human(live.bytes)))
    out = [paint("%s foi desinstalado." % name, WHITE),
           paint("%d sobra(s) tratadas, " % (len(extra) - len(stuck)), WHITE) + paint(human(live.bytes), GREEN, True),
           paint("Para liberar o espaço, use a opção 9 (Esvaziar Lixeira).", GRAY)]
    if stuck:
        out += ["", paint("O Windows não deixou mover (em uso ou precisa de administrador):", YELLOW)]
        out += [paint(fit_path(x["path"], cols() - 10), GRAY) for x in stuck[:8]]
    message("Prontinho", out, YELLOW if stuck else GREEN)
    return True


def screen_memory():
    while True:
        groups, m = heavy_memory()[:40], memory()
        if not groups:
            return message("Memória", [paint("Não consegui ler os processos.", WHITE)], YELLOW)
        top = ["  " + paint("Em uso ", GRAY) + paint(human(m["used"]), PINK, True) + paint("   Livre ", GRAY)
               + paint(human(m["free"]), GREEN, True) + paint("   Reservada ", GRAY) + paint(human(m["commit"]), YELLOW, True), ""]
        k, i, _ = pick("Quem mais usa memória (aproximado)", groups, lambda g, on: mem_row(g, groups[0]["rss"], on), top,
                       hint="F fechar programa   R atualizar", keys="fr")
        g = groups[i]
        if k == "q":
            return
        if k == "f":
            if not g["closable"]:
                message("Esse não", [paint("É do Windows ou é o terminal onde a Faxina está rodando.", WHITE)], YELLOW)
            elif confirm("Fechar %s?" % clean(g["name"]), [
                    paint("Fecha normalmente, como clicar no X. Se houver algo sem salvar, ele avisa.", WHITE)]) and not SIMULATE:
                close_pids(g["pids"])
                time.sleep(1.5)


def screen_purge():
    before = memory()
    if not confirm("Reduzir a memória dos programas abertos?", [
            paint("%s em uso agora." % human(before["used"]), WHITE),
            paint("O efeito é temporário: o Windows já cuida disso sozinho, e os programas", GRAY),
            paint("podem ficar lentos por um instante. Ajuda mais fechar os pesados (opção 3).", GRAY)]):
        return
    if SIMULATE or not WINDOWS:
        return message("Simulação", [paint("Nada foi feito.", WHITE)])
    procs = processes()
    for n, p in enumerate(procs, 1):
        progress("Reduzindo a memória…", n, len(procs), os.path.basename(p[3]))
        handle = kernel32.OpenProcess(0x1100, False, p[0]) if p[0] else None
        if handle:
            kernel32.K32EmptyWorkingSet(handle)
            kernel32.CloseHandle(handle)
    after = memory()
    record("Memória reduzida")
    message("Prontinho", [paint("Memória em uso: %s → %s" % (human(before["used"]), human(after["used"])), WHITE)])


def screen_trash():
    size, count = trash_info()
    if not count:
        return message("Esvaziar Lixeira", [paint("A Lixeira já está vazia.", WHITE)])
    if not confirm("Esvaziar a Lixeira?", [
            paint("%d ite%s na Lixeira " % (count, "m" if count == 1 else "ns"), WHITE, True) + paint("(%s)" % human(size), PINK, True),
            "", paint("Apaga TUDO de vez, inclusive o que já estava lá. Não tem volta.", RED, True)], RED):
        return
    if SIMULATE:
        return message("Prontinho", [paint("Simulação: nada foi apagado.", WHITE)])
    job = threading.Thread(target=empty_trash, daemon=True)
    job.start()
    left, last = size, 0
    while job.is_alive():
        if time.time() - last > .5:
            left, last = trash_info()[0], time.time()
        progress("Esvaziando a Lixeira…", max(0, size - left), max(1, size), "%s de %s" % (human(size - left), human(size)))
        time.sleep(.05)
    progress("Esvaziando a Lixeira…", 1, 1, "Tudo pronto")
    left, remain = trash_info()
    record("Lixeira esvaziada: %d itens, %s" % (count - remain, human(size - left)))
    if remain:
        return message("Quase", [paint("Ainda há %d itens: em uso ou protegidos." % remain, WHITE)], YELLOW)
    message("Prontinho", [paint("Lixeira vazia! ", WHITE) + paint("%s liberados" % human(size), GREEN, True)])


def startup_items():
    items = []
    if WINDOWS and not FAKE_HOME:
        path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        for hive, view, who in ((winreg.HKEY_CURRENT_USER, 0, "seu usuário"),
                                (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY, "todos"),
                                (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY, "todos")):
            try:
                with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as k:
                    items += [(winreg.EnumValue(k, i)[0], who) for i in range(winreg.QueryInfoKey(k)[1])]
            except OSError:
                pass
    for base, who in ((ROAMING, "seu usuário"), (PROGRAMDATA, "todos")):
        items += [(stem(p), who) for p in listdir(os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs", "Startup"))
                  if os.path.basename(p).lower() != "desktop.ini"]
    return [{"name": n or "(padrão)", "who": w} for n, w in dict.fromkeys(items)]


def screen_startup():
    items = startup_items()
    if not items:
        return message("Início automático", [paint("Nada de terceiros inicia com o Windows.", WHITE)])
    while True:
        k, _, _ = pick("O que inicia com o Windows", items,
                       lambda x, on: paint(fit(x["name"], cols() - 32), WHITE if on else GRAY, on) + paint(x["who"], VIOLET),
                       hint="A abrir Configurações para desativar", keys="a")
        if k == "q":
            return
        if k == "a" and WINDOWS and not FAKE_HOME:
            os.startfile("ms-settings:startupapps")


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
        k, i, marked = pick("Arquivos grandes", files, file_row, top, True, marked, "F ver a pasta   Enter Lixeira", "f")
        if k == "q":
            return
        if k == "f":
            reveal(files[i]["path"])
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
    here = HOME
    while True:
        paths = listdir(here)
        sizes = measure(paths, "Medindo as pastas…")
        items = sorted(({"path": p, "size": sizes.get(p, 0), "dir": os.path.isdir(p)}
                        for p in paths), key=lambda x: -x["size"])
        if not items:
            message("Pasta vazia", [paint("Não há nada aqui, ou o Windows não deixou ler.", WHITE)], YELLOW)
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
        k, i, _ = pick("Raio-X das pastas", items, row, top, hint="Enter abrir   F ver a pasta", keys="f")
        if k == "f":
            reveal(items[i]["path"])
        elif k == "enter" and items[i]["dir"]:
            here = items[i]["path"]
        elif k == "q":
            if here == HOME:
                return
            here = os.path.dirname(here)


def screen_history():
    try:
        with open(HISTORY, encoding="utf-8") as f:
            lines = f.read().splitlines()[-(rows() - 12):]
    except OSError:
        lines = []
    message("Histórico", [paint(fit(l, cols() - 8), WHITE) for l in lines] or [paint("Nenhuma limpeza feita ainda.", WHITE)], VIOLET)


MENU = [
    ("Limpeza de arquivos", "caches, temporários e instaladores", screen_clean),
    ("Programas mais pesados", "veja quem ocupa mais e apague por completo", screen_apps),
    ("Uso da memória", "quem mais usa RAM, com opção de fechar", screen_memory),
    ("Reduzir memória", "efeito temporário, sem fechar nada", screen_purge),
    ("Arquivos grandes", "tudo acima de 200 MB nas suas pastas", screen_files),
    ("Raio-X das pastas", "navegue e veja onde está o espaço", screen_folders),
    ("Início automático", "programas que abrem com o Windows", screen_startup),
    ("Histórico", "o que a Faxina já fez", screen_history),
    ("Esvaziar Lixeira", "libera de vez o espaço, sem volta", screen_trash),
]


def home():
    pos = 0
    while True:
        lines = ["", *("  " + gradient(l) for l in LOGO),
                 "  " + paint("limpeza e otimização do seu PC   v" + VERSION, GRAY) + (paint("   MODO SIMULAÇÃO", YELLOW, True) if SIMULATE else ""), ""]
        lines += panel()
        body = []
        for i, (name, desc, _) in enumerate(MENU):
            on = i == pos
            body.append((paint("► ", PINK, True) if on else "  ") + paint("%d  " % (i + 1), CYAN, True)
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
        print("\n".join(box("Programas que mais ocupam espaço", [app_row(a, apps[0]["app"] + apps[0]["data"]) for a in apps], PINK)))
    print("\n".join(box("Quem mais usa memória (aproximado)", [mem_row(g, mem[0]["rss"]) for g in mem], VIOLET)))
    print("\n".join(box("Pode ser limpo: " + human(sum(c.total for c in cats)), [cat_row(c) for c in cats], GREEN)))


INTERACTIVE = False


def main():
    global INTERACTIVE
    if not WINDOWS:
        sys.exit("Este programa é só para Windows. No Mac, use mac/faxina.py.")
    prepare_console()
    if "-h" in sys.argv or "--help" in sys.argv:
        return print(__doc__)
    if "--versao" in sys.argv:
        return print("Faxina Win " + VERSION)
    if "--relatorio" in sys.argv:
        return report()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("Abra em um terminal, ou use --relatorio.")
    INTERACTIVE = True
    try:
        with Screen():
            home()
    except KeyboardInterrupt:
        pass
    print("\n  " + gradient("Até a próxima faxina ♦") + "\n")


if __name__ == "__main__":
    main()
