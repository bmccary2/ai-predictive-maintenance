"""Tiny wrapper around Windows Performance Counters (PDH) via ctypes. No admin rights needed.

Used for disk latency ("Avg. Disk sec/Read"), which psutil can't measure accurately on Windows.
"""
import ctypes
import sys
from ctypes import wintypes

PDH_FMT_DOUBLE = 0x00000200
PDH_FMT_NOCAP100 = 0x00008000


class _FmtValue(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("_pad", wintypes.DWORD), ("doubleValue", ctypes.c_double)]


class PerfCounters:
    """Collect a set of counters; each read() returns the average since the previous read()."""

    def __init__(self, paths: dict[str, str]):
        if sys.platform != "win32":
            raise OSError("Windows only")
        self._pdh = ctypes.WinDLL("pdh.dll")
        self._query = wintypes.HANDLE()
        self._check(self._pdh.PdhOpenQueryW(None, None, ctypes.byref(self._query)))
        self._counters = {}
        for name, path in paths.items():
            h = wintypes.HANDLE()
            # English names work regardless of the Windows display language
            if self._pdh.PdhAddEnglishCounterW(self._query, path, None, ctypes.byref(h)) == 0:
                self._counters[name] = h
        self._pdh.PdhCollectQueryData(self._query)  # first sample primes rate counters

    @staticmethod
    def _check(status: int):
        if status != 0:
            raise OSError(f"PDH error 0x{status & 0xFFFFFFFF:08X}")

    def read(self) -> dict[str, float]:
        out = {}
        if self._pdh.PdhCollectQueryData(self._query) != 0:
            return out
        for name, h in self._counters.items():
            v = _FmtValue()
            if self._pdh.PdhGetFormattedCounterValue(h, PDH_FMT_DOUBLE | PDH_FMT_NOCAP100, None, ctypes.byref(v)) == 0:
                out[name] = v.doubleValue
        return out

    def close(self):
        self._pdh.PdhCloseQuery(self._query)


DISK_LATENCY_COUNTERS = {
    "read_s": r"\PhysicalDisk(_Total)\Avg. Disk sec/Read",
    "write_s": r"\PhysicalDisk(_Total)\Avg. Disk sec/Write",
    "transfers_s": r"\PhysicalDisk(_Total)\Disk Transfers/sec",
}


class DiskLatency:
    """Average disk response time (ms) since the previous call. NaN when unavailable or idle."""

    def __init__(self):
        try:
            self._pc = PerfCounters(DISK_LATENCY_COUNTERS)
        except OSError:
            self._pc = None

    def read(self) -> float:
        if self._pc is None:
            return float("nan")
        v = self._pc.read()
        if not v or v.get("transfers_s", 0) < 1:
            return float("nan")  # idle disk: no meaningful latency
        return 1000 * max(v.get("read_s", 0.0), v.get("write_s", 0.0))


if __name__ == "__main__":
    import time
    d = DiskLatency()
    for _ in range(5):
        time.sleep(1)
        print(f"disk latency: {d.read():.3f} ms")
