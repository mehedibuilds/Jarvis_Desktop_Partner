"""PC vitals for the dashboard: disk and (when there is an NVIDIA card) GPU. Standard library plus psutil.

GPU load comes from `nvidia-smi`, which ships with the NVIDIA driver. Without that tool the answer is
None and the dashboard says "no data" instead of inventing a number.
"""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

_CACHE: dict = {"at": 0.0, "value": None}
GPU_EVERY = 8.0        # seconds: asking the driver is slower than reading the CPU


def disk() -> tuple[float, float, float]:
    """(percent used, used GB, total GB) of the drive the home folder lives on."""
    import psutil
    root = Path.home().anchor or "/"
    u = psutil.disk_usage(root)
    return u.percent, round(u.used / 2**30), round(u.total / 2**30)


def parse_gpu(out: str) -> dict | None:
    """First line of: `utilization.gpu, memory.used, memory.total, name` (nounits, csv)."""
    line = next((ln for ln in out.splitlines() if ln.strip()), "")
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 4:
        return None
    try:
        return {"gpu": float(parts[0]), "gpu_mem_used_gb": round(float(parts[1]) / 1024, 1),
                "gpu_mem_total_gb": round(float(parts[2]) / 1024, 1), "gpu_name": ",".join(parts[3:])}
    except ValueError:
        return None


def gpu() -> dict | None:
    now = time.monotonic()
    if now - _CACHE["at"] < GPU_EVERY:
        return _CACHE["value"]
    _CACHE["at"] = now
    exe = shutil.which("nvidia-smi")
    value = None
    if exe:
        try:
            r = subprocess.run([exe, "--query-gpu=utilization.gpu,memory.used,memory.total,name",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3, check=False,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            value = parse_gpu(r.stdout) if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            value = None
    _CACHE["value"] = value
    return value


def vitals() -> dict:
    import psutil
    vm = psutil.virtual_memory()
    pct, used, total = disk()
    out = {"cpu": psutil.cpu_percent(None), "ram": vm.percent, "ram_used_gb": round(vm.used / 2**30, 1),
           "ram_total_gb": round(vm.total / 2**30, 1), "disk": pct, "disk_used_gb": used, "disk_total_gb": total}
    g = gpu()
    out.update(g if g else {"gpu": None})
    return out
