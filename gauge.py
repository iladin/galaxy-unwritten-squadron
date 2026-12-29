"""What this PC has, and what the game and everything else use of it. Windows only, no packages needed."""
import ctypes, os, sys, time
from ctypes import wintypes as w

GAME_EXE = "spacefreelancer-win64-shipping.exe"   # the game's own process, not its starter
GB = 1024 ** 3


class MemoryStatus(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("load", w.DWORD)] + [(n, ctypes.c_ulonglong) for n in (
        "total", "free", "page_total", "page_free", "virtual_total", "virtual_free", "extended")]


class ProcessEntry(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD),
                ("threads", w.DWORD), ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD), ("name", w.WCHAR * 260)]


class ProcessMemory(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("faults", w.DWORD)] + [(n, ctypes.c_size_t) for n in (
        "peak", "used", "a", "b", "c", "d", "pagefile", "pagefile_peak")]


class CounterValue(ctypes.Structure):       # PDH_FMT_COUNTERVALUE_ITEM_W with a 64-bit number in it
    _fields_ = [("name", w.LPWSTR), ("status", w.DWORD), ("value", ctypes.c_longlong)]


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(ProcessEntry)]
    k.OpenProcess.restype = w.HANDLE
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.CloseHandle.argtypes = [w.HANDLE]
    k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.POINTER(ProcessMemory), w.DWORD]
    k.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 4
    return k


class GpuCounters:
    """Graphics memory by process, from Windows' own counters: works for every make of card."""

    def __init__(self):
        self.pdh = p = ctypes.WinDLL("pdh")
        self.query, self.by_process, self.by_adapter = w.HANDLE(), w.HANDLE(), w.HANDLE()
        p.PdhAddEnglishCounterW.argtypes = [w.HANDLE, w.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(w.HANDLE)]
        p.PdhCollectQueryData.argtypes = [w.HANDLE]
        p.PdhGetFormattedCounterArrayW.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD), ctypes.c_void_p]
        if p.PdhOpenQueryW(None, None, ctypes.byref(self.query)):
            raise OSError("no performance counters")
        for path, counter in ((r"\GPU Process Memory(*)\Dedicated Usage", self.by_process),
                              (r"\GPU Adapter Memory(*)\Dedicated Usage", self.by_adapter)):
            if p.PdhAddEnglishCounterW(self.query, path, None, ctypes.byref(counter)):
                raise OSError("no graphics memory counters")

    def _values(self, counter):
        size, count = w.DWORD(0), w.DWORD(0)
        self.pdh.PdhGetFormattedCounterArrayW(counter, 0x400, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return []
        buffer = ctypes.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(counter, 0x400, ctypes.byref(size), ctypes.byref(count), buffer):
            return []
        items = ctypes.cast(buffer, ctypes.POINTER(CounterValue))
        return [(items[i].name, items[i].value) for i in range(count.value) if items[i].status in (0, 1)]

    def read(self, total):
        """-> (bytes used on the busiest card, {pid: bytes})"""
        if self.pdh.PdhCollectQueryData(self.query):
            return 0, {}
        used = max((v for _, v in self._values(self.by_adapter)), default=0)
        by_pid = {}
        for name, value in self._values(self.by_process):       # "pid_1234_luid_0x..._phys_0"
            if 0 < value <= (total or value):                    # Windows reports nonsense for its own desktop process
                pid = int(name.split("_")[1])
                by_pid[pid] = by_pid.get(pid, 0) + value
        return used, by_pid


def graphics_card():
    """(name, bytes of its own memory) of the card with the most, or (None, 0)."""
    import winreg
    best = (None, 0)
    path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(20):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{path}\\{i:04}") as key:
                size = winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0]
                size = int.from_bytes(size, "little") if isinstance(size, bytes) else int(size)
                if size > best[1]:
                    best = (winreg.QueryValueEx(key, "DriverDesc")[0], size)
        except OSError:
            continue
    return best


def processor():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return " ".join(winreg.QueryValueEx(key, "ProcessorNameString")[0].split())
    except OSError:
        return "Processor"


class Gauge:
    def __init__(self):
        self.k = _kernel()
        self.card, self.card_total = graphics_card()
        self.cpu, self.threads = processor(), os.cpu_count() or 4
        try:
            self.gpu = GpuCounters()
        except OSError:
            self.gpu = None
        self.last = None      # (pid, processor seconds, when) of the game

    def processes(self):
        shot, entry, out = self.k.CreateToolhelp32Snapshot(2, 0), ProcessEntry(), []
        entry.size = ctypes.sizeof(entry)
        more = self.k.Process32FirstW(shot, ctypes.byref(entry))
        while more:
            out.append((entry.pid, entry.name))
            more = self.k.Process32NextW(shot, ctypes.byref(entry))
        self.k.CloseHandle(shot)
        return out

    def _look(self, pid):
        """(bytes in memory, processor seconds) of a process, or (0, 0) when Windows does not tell."""
        handle = self.k.OpenProcess(0x1000, False, pid)
        if not handle:
            return 0, 0
        memory, times = ProcessMemory(), [w.FILETIME() for _ in range(4)]
        memory.size = ctypes.sizeof(memory)
        self.k.K32GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.size)
        self.k.GetProcessTimes(handle, *(ctypes.byref(t) for t in times))
        self.k.CloseHandle(handle)
        return memory.used, sum((t.dwHighDateTime << 32 | t.dwLowDateTime) / 1e7 for t in times[2:])

    def read(self, ours=()):
        """One reading, sizes in GB. ours: process ids of our own model servers."""
        memory = MemoryStatus()
        memory.size = ctypes.sizeof(memory)
        self.k.GlobalMemoryStatusEx(ctypes.byref(memory))
        vram_used, vram = self.gpu.read(self.card_total) if self.gpu else (0, {})
        game, others, mine = None, {}, [0, 0]
        for pid, name in self.processes():
            used, seconds = self._look(pid)
            if name.lower() == GAME_EXE:
                now, share = time.monotonic(), None
                if self.last and self.last[0] == pid and now > self.last[2]:
                    share = round(100 * (seconds - self.last[1]) / (now - self.last[2]) / self.threads)
                self.last = (pid, seconds, now)
                game = {"ram": used / GB, "vram": vram.get(pid, 0) / GB, "cpu_percent": share}
            elif pid in ours:
                mine[0] += used
                mine[1] += vram.get(pid, 0)
            elif pid > 4 and name.lower() not in ("memory compression", "memcompression", "registry"):
                row = others.setdefault(name.rsplit(".", 1)[0], [0, 0])
                row[0] += used
                row[1] += vram.get(pid, 0)
        def top(i, least):
            rows = sorted(((v[i] / GB, n) for n, v in others.items()), reverse=True)
            return [{"name": n, "gb": round(g, 1)} for g, n in rows[:4] if g >= least]
        rounded = game and {k: round(v, 1) if isinstance(v, float) else v for k, v in game.items()}
        return {"cpu": self.cpu, "threads": self.threads, "card": self.card, "game": rounded,
                "ram": {"total": round(memory.total / GB, 1), "free": round(memory.free / GB, 1), "models": round(mine[0] / GB, 1), "top": top(0, 0.5)},
                "vram": {"total": round(self.card_total / GB, 1), "used": round(vram_used / GB, 1), "models": round(mine[1] / GB, 1), "top": top(1, 0.5)}}


if __name__ == "__main__":
    import json
    gauge = Gauge()
    start = time.perf_counter()
    print(json.dumps(gauge.read(), indent=1))
    print(f"{time.perf_counter() - start:.2f} s", file=sys.stderr)
