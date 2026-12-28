"""Abre o programa do Windows em um terminal virtual, navega e sai. Precisa do pywinpty."""
import re
import sys
import threading
import time

from winpty import PtyProcess

sys.stdout.reconfigure(encoding="utf-8")
app = PtyProcess.spawn(sys.argv[1:], dimensions=(34, 100))
text = []


def pump():
    try:
        while True:
            text.append(app.read(4096))
    except EOFError:
        pass


threading.Thread(target=pump, daemon=True).start()


def expect(want, answer, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if want in re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", "".join(text)):
            text.clear()
            if answer:
                app.write(answer)
            return
        time.sleep(.1)
    sys.exit("esperava %r em:\n%s" % (want, "".join(text)[-3000:]))


expect("O que vamos fazer", "\x1b[B")
expect("► 2", "8")
expect("Histórico", "x")
expect("O que vamos fazer", "3")
expect("Quem mais usa", "q")
expect("O que vamos fazer", "q")
expect("Até a próxima", None)
print("ok terminal interativo")
