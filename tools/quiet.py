"""Does the window's engine (WebView2) go anywhere by itself? Nowhere is right.

    python tools/quiet.py [seconds]

Opens the program's real window beside the screen, on a made-up vault, touches
nothing for 90 seconds (it used to look for newer parts of itself a minute
after the start) and tells what the engine tried, by three witnesses:

- the proxy it is given (reliquary/webproxy.py): what was asked of it;
- the engine's own net log: every address it wanted, and any UDP;
- Windows' list of connections: where it was really connected. This one also
  sees what goes past the proxy, and so past the «Приватность» log.

WebView2 is updated by Windows, and a new version may have new wishes: they
are switched off in webproxy.QUIET. The real vaults are not touched. The exit
code is 0 when it was quiet.
"""
import ctypes
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import types
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run  # noqa: E402  (not as a program: no other copy is looked for)
from reliquary import webproxy  # noqa: E402


class Process(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD),
                ("pid", wintypes.DWORD), ("heap", ctypes.c_void_p),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent", wintypes.DWORD), ("priority", ctypes.c_long),
                ("flags", wintypes.DWORD), ("exe", wintypes.WCHAR * 260)]


def engine():
    """The ids of the engine's processes this program started."""
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = wintypes.HANDLE(kernel32.CreateToolhelp32Snapshot(2, 0))
    one, rows = Process(), []
    one.size = ctypes.sizeof(one)
    more = kernel32.Process32FirstW(snap, ctypes.byref(one))
    while more:
        rows.append((one.pid, one.parent, one.exe.lower()))
        more = kernel32.Process32NextW(snap, ctypes.byref(one))
    kernel32.CloseHandle(snap)
    family = {os.getpid()}
    for _ in range(5):  # children of children
        family |= {pid for pid, parent, _ in rows if parent in family}
    return {pid for pid, _, exe in rows
            if pid in family and exe == "msedgewebview2.exe"}


def connections():
    """(process id, address) of every TCP connection of this computer."""
    ask = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    for family, row in ((socket.AF_INET, "<I4sI4sII"),
                        (socket.AF_INET6, "<16sII16sIIII")):
        size = wintypes.DWORD(0)
        ask(None, ctypes.byref(size), 0, family, 5, 0)
        size.value += 4096  # some more may open meanwhile
        table = ctypes.create_string_buffer(size.value)
        if ask(table, ctypes.byref(size), 0, family, 5, 0):
            continue
        for n in range(struct.unpack_from("<I", table)[0]):
            found = struct.unpack_from(row, table, 4 + n * struct.calcsize(row))
            state, ip, port, pid = (found[0], *found[3:]) \
                if family == socket.AF_INET else (found[6], found[3], found[5], found[7])
            ip = socket.inet_ntop(family, ip)
            if state != 2 and ip not in ("127.0.0.1", "0.0.0.0", "::", "::1"):
                yield pid, f"{ip}:{socket.ntohs(port & 0xFFFF)}"


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 90
    folder = tempfile.mkdtemp(prefix="lv-quiet-")
    netlog = os.path.join(folder, "net.json")
    asked, wanted, connected = {}, {}, {}
    began, over = time.time(), threading.Event()

    head, args = webproxy._recv_head, webproxy.WebProxy.browser_args

    def recv_head(sock):
        found = head(sock)
        line = " ".join(found[0].split("\r\n", 1)[0].split(" ")[:2])
        asked.setdefault(line, round(time.time() - began))
        return found

    webproxy._recv_head = recv_head
    webproxy.WebProxy.browser_args = lambda self, page: \
        f'{args(self, page)} --log-net-log="{netlog}"'
    run.window_place = lambda vault, screens: \
        {"width": 900, "height": 600, "x": -5000, "y": 100}

    def watch():
        mine, looked = set(), 0
        while not over.is_set():
            if time.time() - looked > .5:
                mine, looked = mine | engine(), time.time()
            for pid, address in connections():
                if pid in mine:
                    connected.setdefault(address, round(time.time() - began))
            time.sleep(.05)

    def close():
        app = made[0]
        time.sleep(3)
        app.api_create({"password": "only for this window"})
        time.sleep(max(0, seconds - 3))
        run.close_windows()

    made, start = [], run.App.start

    def app_start(self):
        made.append(self)
        threading.Thread(target=close, daemon=True).start()
        return start(self)

    run.App.start = app_start
    threading.Thread(target=watch, daemon=True).start()
    try:
        run.main(types.SimpleNamespace(
            vault=os.path.join(folder, "vault"), home=folder, browser=False,
            selftest=None, links=[]))
        over.set()
        time.sleep(2)  # the engine ends its log
        with open(netlog, encoding="utf-8", errors="replace") as f:
            log = f.read()
        for url in re.findall(r'"url":"((?:https?|wss?)://[^"?]+)', log):
            if not url.split("/")[2].startswith("127.0.0.1"):
                wanted[url] = None  # when: only the log's own clock knows
        # DNS and QUIC: Windows' list is of TCP alone
        sent = re.search(r'"UDP_BYTES_SENT":(\d+)', log)
        if sent is None or re.search(rf'"type":{sent[1]}\b', log):
            wanted["something by UDP (DNS, QUIC)"] = None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    for name, found in (("asked the proxy for", asked), ("wanted", wanted),
                        ("was connected past the proxy to", connected)):
        for what, second in found.items():
            print(f"it {name} {what}" +
                  (f" ({second} s after the start)" if second is not None else ""))
    quiet = not (asked or wanted or connected)
    print(f"{round(time.time() - began)} s:", "quiet" if quiet else "NOT quiet")
    return 0 if quiet else 1


if __name__ == "__main__":
    sys.exit(main())
