"""Lectures CPU, mémoire, disque et débit réseau."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

import psutil

HISTORY = 60

_SKIP_FS = {
    "squashfs",
    "tmpfs",
    "devtmpfs",
    "overlay",
    "efivarfs",
    "proc",
    "sysfs",
    "cgroup",
    "cgroup2",
    "autofs",
    "nsfs",
    "ramfs",
    "fuse.portal",
    "pstore",
    "securityfs",
    "debugfs",
    "tracefs",
    "configfs",
    "fusectl",
    "binfmt_misc",
    "mqueue",
    "hugetlbfs",
}


@dataclass
class DiskInfo:
    mount: str
    fstype: str
    total: int
    used: int
    free: int
    percent: float


@dataclass
class Snapshot:
    cpu: float
    cores: list[float]
    physical: int
    logical: int
    freq_mhz: float | None
    mem_used: int
    mem_total: int
    mem_percent: float
    disk_mount: str
    disk_fstype: str
    disk_used: int
    disk_total: int
    disk_free: int
    disk_percent: float
    iface: str | None
    rx_bps: float
    tx_bps: float
    rx_hist: list[float]
    tx_hist: list[float]


def fmt_bytes(num: float) -> str:
    value = max(0.0, float(num))
    units = ("o", "Ko", "Mo", "Go", "To")
    for unit in units:
        if value < 1024 or unit == "To":
            if unit == "o":
                return f"{value:.0f} o"
            digits = 0 if value >= 100 else 1
            return f"{value:.{digits}f}".replace(".", ",") + f" {unit}"
        value /= 1024.0
    return "0 o"


def fmt_rate(num: float) -> str:
    return fmt_bytes(num) + "/s"


def fmt_percent(value: float) -> str:
    return f"{max(0.0, min(100.0, value)):.0f} %"


def fmt_freq(mhz: float) -> str:
    if mhz >= 1000:
        return f"{mhz / 1000:.1f} GHz".replace(".", ",")
    return f"{mhz:.0f} MHz"


def list_disks() -> list[DiskInfo]:
    found: list[DiskInfo] = []
    seen: set[str] = set()
    for part in psutil.disk_partitions(all=False):
        mount = part.mountpoint
        if part.fstype in _SKIP_FS or mount in seen:
            continue
        if mount.startswith("/snap") or mount.startswith("/run") or mount.startswith("/sys"):
            continue
        info = _usage(mount, part.fstype)
        if info is None:
            continue
        seen.add(mount)
        found.append(info)
    found.sort(key=lambda disk: (disk.mount != "/", disk.mount))
    return found


def read_disk(mount: str) -> DiskInfo | None:
    info = _usage(mount, _fstype(mount))
    if info is not None:
        return info
    if mount != "/":
        return _usage("/", _fstype("/"))
    return None


def _fstype(mount: str) -> str:
    for part in psutil.disk_partitions(all=False):
        if part.mountpoint == mount:
            return part.fstype
    return ""


def _usage(mount: str, fstype: str) -> DiskInfo | None:
    try:
        usage = psutil.disk_usage(mount)
    except (OSError, PermissionError):
        return None
    return DiskInfo(
        mount=mount,
        fstype=fstype,
        total=int(usage.total),
        used=int(usage.used),
        free=int(usage.free),
        percent=float(usage.percent),
    )


def default_iface() -> str | None:
    try:
        lines = open("/proc/net/route", encoding="ascii").read().splitlines()[1:]
    except OSError:
        return None
    for line in lines:
        fields = line.split()
        if len(fields) >= 2 and fields[1] == "00000000":
            return fields[0]
    return None


class Sampler:
    """Échantillonne sans bloquer après l'initialisation."""

    def __init__(self) -> None:
        self.logical = psutil.cpu_count(logical=True) or 1
        self.physical = psutil.cpu_count(logical=False) or self.logical
        self.rx_hist: deque[float] = deque(maxlen=HISTORY)
        self.tx_hist: deque[float] = deque(maxlen=HISTORY)

        self.iface, self._rx, self._tx = self._read_net()
        started = time.monotonic()
        cores = psutil.cpu_percent(interval=0.25, percpu=True) or [0.0]
        now = time.monotonic()
        iface, rx, tx = self._read_net()
        dt = max(now - started, 0.05)
        self.iface = iface
        self._rx, self._tx = rx, tx
        self._t = now
        self.cores = [float(value) for value in cores]
        self.cpu = sum(self.cores) / len(self.cores)
        self.rx_bps = max(0.0, (rx - self._rx) / dt) if False else max(0.0, 0.0)
        # Le premier intervalle CPU a déjà consommé le temps : on mesure le
        # débit sur cette même fenêtre, avec les compteurs pris avant/après.
        # `_rx` vient d'être écrasé, donc on recalcule proprement ci-dessous.
        self.rx_bps = 0.0
        self.tx_bps = 0.0
        self._seed_net(started, now)

    def _seed_net(self, started: float, now: float) -> None:
        # Relecture impossible du compteur passé : l'init a stocké la fin.
        # Le premier point utile arrive au tick suivant (1 s). On laisse
        # l'historique vide pour ne pas dessiner un faux zéro prolongé.
        del started, now

    def sample(self, disk_mount: str) -> Snapshot:
        cores = psutil.cpu_percent(interval=None, percpu=True)
        if cores:
            self.cores = [float(value) for value in cores]
            self.cpu = sum(self.cores) / len(self.cores)

        now = time.monotonic()
        iface, rx, tx = self._read_net()
        dt = max(now - self._t, 0.05)
        self.rx_bps = max(0.0, (rx - self._rx) / dt)
        self.tx_bps = max(0.0, (tx - self._tx) / dt)
        self._rx, self._tx = rx, tx
        self._t = now
        self.iface = iface
        self.rx_hist.append(self.rx_bps)
        self.tx_hist.append(self.tx_bps)

        memory = psutil.virtual_memory()
        disk = read_disk(disk_mount)
        freq = _freq()
        if disk is None:
            disk = DiskInfo(disk_mount or "/", "", 0, 0, 0, 0.0)

        return Snapshot(
            cpu=self.cpu,
            cores=list(self.cores),
            physical=self.physical,
            logical=self.logical,
            freq_mhz=freq,
            mem_used=int(memory.used),
            mem_total=int(memory.total),
            mem_percent=float(memory.percent),
            disk_mount=disk.mount,
            disk_fstype=disk.fstype,
            disk_used=disk.used,
            disk_total=disk.total,
            disk_free=disk.free,
            disk_percent=disk.percent,
            iface=self.iface,
            rx_bps=self.rx_bps,
            tx_bps=self.tx_bps,
            rx_hist=list(self.rx_hist),
            tx_hist=list(self.tx_hist),
        )

    def _read_net(self) -> tuple[str | None, int, int]:
        counters = psutil.net_io_counters(pernic=True)
        iface = default_iface()
        if iface and iface in counters:
            item = counters[iface]
            return iface, int(item.bytes_recv), int(item.bytes_sent)
        recv = sent = 0
        for name, item in counters.items():
            if name == "lo":
                continue
            recv += int(item.bytes_recv)
            sent += int(item.bytes_sent)
        return None, recv, sent


def _freq() -> float | None:
    try:
        freq = psutil.cpu_freq()
    except (OSError, PermissionError):
        return None
    if freq is None or not freq.current:
        return None
    return float(freq.current)
