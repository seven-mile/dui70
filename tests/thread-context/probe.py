"""Opt-in x64 thread lifecycle observations. Each case owns a fresh process."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

# These RVAs are meaningful only for the corresponding image bytes.
DUI_SLOTS = {
    "2080e43f5d997a3bd9827f38d8f3029d88f77a7f301966fba10ec0acad9aa556": 0x181DE4,
    "bbc649a131309e29ad6886673df37824f8c9ebb15903a1a10ae0c833361eb24f": 0x181DE8,
}
DUSER = "ed0ffc71966566e504733012435935788c236b4ac5e006a29899ae194840d327"
PTR, DWORD = c.c_void_p, c.c_uint32
INVALID = 0x80070057
CASES = (0, 1, 2, 3, 4, 0x10002, 0x20002, 0x40002)


class InitGadget(c.Structure):
    _fields_ = [("size", DWORD), ("mode", DWORD), ("pump", DWORD),
                ("option", DWORD), ("context", PTR)]


def check(ok, what):
    if not ok:
        raise RuntimeError(what)


def fn(lib, name, result, *args):
    f = getattr(lib, name)
    f.argtypes, f.restype = args, result
    return f


def load(kernel, path, allowed):
    path = path.resolve(strict=True)
    digest = sha256(path.read_bytes()).hexdigest()
    check(digest in allowed, f"Unsupported {path.name} SHA-256 {digest}")
    lib = c.WinDLL(str(path), use_last_error=True)
    buf = c.create_unicode_buffer(32768)
    count = kernel.GetModuleFileNameW(PTR(lib._handle), buf, len(buf))
    check(0 < count < len(buf) and path.samefile(buf.value), f"Wrong image for {path}")
    return lib, digest


def read(addr, kind=DWORD):
    return kind.from_address(addr).value


def run(path, mode, sharing):
    kernel, user, ole = c.windll.kernel32, c.windll.user32, c.windll.ole32
    buf = c.create_unicode_buffer(32768)
    check(0 < kernel.GetSystemDirectoryW(buf, len(buf)) < len(buf), "system path")
    system = Path(buf.value)
    du, _ = load(kernel, system / "duser.dll", {DUSER})
    dui, digest = load(kernel, path or system / "dui70.dll", DUI_SLOTS)
    tls = fn(kernel, "TlsGetValue", PTR, DWORD)
    init = fn(dui, "InitThread", DWORD, DWORD)
    release = fn(dui, "UnInitThread", DWORD)
    start = fn(dui, "InitProcessPriv", DWORD, DWORD, PTR, c.c_bool, c.c_bool, c.c_bool)
    finish = fn(dui, "UnInitProcessPriv", DWORD, PTR)
    gadgets = fn(du, "InitGadgets", PTR, c.POINTER(InitGadget))
    delete = fn(du, "DeleteHandle", DWORD, PTR)
    pump = fn(dui, "StartMessagePump", c.c_int)
    stop = fn(dui, "StopMessagePump", None)
    el_slot = dui._handle + DUI_SLOTS[digest]
    thread_slot = du._handle + 0x8F158
    shared = du._handle + 0x907F8
    hook = du._handle + 0x8F168
    thread_safe = du._handle + 0x8F150

    def state():
        el = tls(read(el_slot))
        thread = tls(read(thread_slot))
        check(el and thread, "missing thread state")
        ctx = read(thread + 0x20C0, PTR)
        check(ctx and ctx == read(el, PTR), "different contexts in the two TLS records")
        return el, thread, ctx

    def other_thread():
        check(ole.CoInitializeEx(None, 2) >= 0, "worker COM")
        try:
            result = init(mode)
            if result:
                check(mode == 1 and result == 0x80040020, f"worker init {result:#x}")
                return "rejected"
            try:
                check(mode != 1, "unexpected second thread in mode 1")
                other = state()
                check(all(x != y for x, y in zip(original, other)), "state reused by worker")
                check(read(shared, PTR) == srt, "different shared thread")
                return "distinct"
            finally:
                check(release() == 0, "worker release")
        finally:
            ole.CoUninitialize()

    def join(request):
        # Exercise DUser directly, since dui70 always supplies a null context.
        desc = InitGadget(c.sizeof(InitGadget), request, 3, 0, ctx)
        handle = gadgets(c.byref(desc))
        error = c.get_last_error() & 0xFFFFFFFF
        if handle:
            try:
                check(request == mode == 3 and handle == ctx, "unexpected shared context")
            finally:
                status = delete(handle)
            return f"same (DeleteHandle={status}, TLS={bool(tls(read(thread_slot)))})"
        check((request == 2 or mode == 2) and error == INVALID, f"join {error:#x}")
        return "rejected"

    def dispatch():
        seen = []
        timer_proc = c.WINFUNCTYPE(None, PTR, DWORD, c.c_size_t, DWORD)
        set_timer = fn(user, "SetTimer", c.c_size_t, PTR, c.c_size_t, DWORD, timer_proc)
        kill_timer = fn(user, "KillTimer", c.c_int, PTR, c.c_size_t)

        @timer_proc
        def tick(hwnd, message, ident, stamp):
            seen.append((kernel.GetCurrentThreadId(), message, ident))
            stop()

        timer = set_timer(None, 0, 10, tick)
        check(timer, "SetTimer")
        try:
            check(pump() == 0, "pump return")
            check(seen == [(kernel.GetCurrentThreadId(), 0x113, timer)], "WM_TIMER dispatch")
        finally:
            kill_timer(None, timer)

    check(ole.CoInitializeEx(None, 2) >= 0, "COM")
    check(start(14, None, False, True, True) == 0, "process init")
    try:
        result = init(mode)
        if mode == 4:
            check(result == INVALID and not tls(read(el_slot)), "fresh mode 4")
            print("mode 4 rejected, DirectUI TLS cleared")
            return
        check(result == 0, f"InitThread {result:#x}")
        original = state()
        el, thread, ctx = original
        srt = read(shared, PTR)
        profile = read(el + 0x1C)
        check(bool(read(thread_safe)) == (mode != 1), 'thread safety mode')
        check(read(ctx + 0x50) == (mode & 0xFFFF), "context mode")
        check(bool(srt) == (mode != 1) and srt != thread, "shared thread")
        if mode >> 16:
            check(profile == {1: 2, 2: 3, 4: 4}[mode >> 16], 'profile selection')
        check(read(hook, PTR), "missing message pump integration")
        check(read(el + 8) == 1, "initial refcount")
        check(init(4) == 0 and state() == original and read(el + 8) == 2, "nested init")
        check(release() == 0 and state() == original and read(el + 8) == 1, "nested release")
        with ThreadPoolExecutor(max_workers=1) as worker:
            second = worker.submit(other_thread).result()
            joins = [worker.submit(join, x).result() for x in (2, 3)] if sharing else []
        dispatch()
        user.PostQuitMessage(37)
        check(pump() == 0, "pump should return zero even for WM_QUIT(37)")
        check(release() == 0 and not tls(read(el_slot)), "final release")
        remaining = read(du._handle + 0x907F0)
        if sharing and mode == 3:
            # An explicit join has different ownership. Report the residual
            # state in this short-lived subprocess. Do not guess another release.
            print(f"After explicit sharing: app threads={remaining}, "
                  f"SRT={bool(read(shared, PTR))}, hook={bool(read(hook, PTR))}")
        else:
            check(not remaining and not read(shared, PTR) and not read(hook, PTR),
                  "DUser resources still active")
        check(release() == 0x8004000A, "unpaired release")
        if mode == 1:
            # Keep DUser loaded. Mode 0 inherits the global policy while
            # modes 2 and 3 require a thread-safe process.
            check(init(0) == 0, "mode 0 after mode 1")
            check(not read(thread_safe) and not read(shared, PTR), "mode 0 policy")
            check(release() == 0, "release mode 0")
            for requested in (2, 3):
                check(init(requested) == 0x80040020, f"mode {requested} after mode 1")
                check(not tls(read(el_slot)), "failed init left TLS behind")
            print("After mode 1: mode 0 inherited single-thread policy, 2 and 3 rejected")
        print(f"{digest[:12]} mode={mode:#x} profile={profile} shared={bool(srt)} "
              f"worker={second} join(2,3)={joins} WM_TIMER delivered")
    finally:
        check(finish(None) == 0, "process release")
        ole.CoUninitialize()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", type=Path, help="verified dui70.dll, defaults to System32")
    parser.add_argument("--case", type=int, choices=CASES, help=argparse.SUPPRESS)
    parser.add_argument("--sharing", action="store_true",
                        help="isolate direct DUser joins, which can leave a thread record until exit")
    args = parser.parse_args()
    check(sys.platform == "win32" and c.sizeof(PTR) == 8, "requires x64 Windows Python")
    check(not args.sharing or args.case in (None, 2, 3), "sharing mode")
    if args.case is None:
        for case in ((2, 3) if args.sharing else CASES):
            subprocess.run([sys.executable, __file__, *sys.argv[1:], "--case", str(case)],
                           timeout=15, check=True)
    else:
        run(args.dll, args.case, args.sharing)
