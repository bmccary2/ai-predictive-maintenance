"""What this Windows PC is made of: processor, graphics, memory, drives (no admin rights needed)."""
import json
import re

import streamlit as st

from hw_health import _powershell

# SMBIOS memory type codes (DMTF DSP0134)
MEMORY_TYPES = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 27: "LPDDR", 28: "LPDDR2", 29: "LPDDR3",
                30: "LPDDR4", 34: "DDR5", 35: "LPDDR5"}

# Serial numbers and the PC's name are left out on purpose. Win32_VideoController caps graphics memory
# at 4 GB, so the real size comes from the driver's registry entry.
SCRIPT = r"""
$vram = @{}
Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*' -ErrorAction SilentlyContinue |
  ForEach-Object { if ($_.DriverDesc) { $vram[$_.DriverDesc] = $_.'HardwareInformation.qwMemorySize' } }
@{
  system = @(Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model)
  board  = @(Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer, Product)
  os     = @(Get-CimInstance Win32_OperatingSystem | Select-Object Caption)
  cpu    = @(Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors)
  gpu    = @(Get-CimInstance Win32_VideoController | Where-Object { $_.PNPDeviceID -like 'PCI*' } |
             ForEach-Object { @{ Name = $_.Name; Bytes = $vram[$_.Name] } })
  memory = @(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity, ConfiguredClockSpeed, SMBIOSMemoryType, Manufacturer)
  drive  = @(Get-PhysicalDisk | Where-Object { $_.BusType -ne 'USB' } | Select-Object FriendlyName, MediaType, BusType, Size)
} | ConvertTo-Json -Depth 4 -Compress
"""


def _clean(name: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\((R|TM|C)\)", "", name or "", flags=re.I)).strip()


def _size(n: float) -> str:
    """Drive size the way it is sold (decimal units)."""
    return f"{n / 1e12:.1f}".removesuffix(".0") + " TB" if n >= 0.95e12 else f"{n / 1e9:.0f} GB"


@st.cache_data(ttl="1d", show_spinner="Reading this PC's specs...")
def read_specs() -> list[tuple[str, str, str]]:
    """(part, name, details) rows. Raises if Windows returns nothing, so a failure isn't cached."""
    d = json.loads(_powershell(SCRIPT, timeout=60))
    rows = []
    windows = "".join(_clean(o["Caption"]).removeprefix("Microsoft ") for o in d["os"][:1])
    for s in d["system"][:1]:
        maker, model = _clean(s["Manufacturer"]), _clean(s["Model"])
        board = " ".join(_clean(b[k]) for b in d["board"][:1] for k in ("Manufacturer", "Product"))
        rows.append(("Computer", model if model.lower().startswith(maker.lower()) else f"{maker} {model}",
                     ", ".join(x for x in (windows, f"motherboard {board}" if board else "") if x)))
    for c in d["cpu"]:
        rows.append(("Processor (CPU)", _clean(c["Name"]),
                     f"{c['NumberOfCores']} cores, {c['NumberOfLogicalProcessors']} threads"))
    # The card with its own memory first
    for g in sorted(d["gpu"], key=lambda g: -(g["Bytes"] or 0)):
        rows.append(("Graphics (GPU)", _clean(g["Name"]),
                     f"{g['Bytes'] / 2**30:.0f} GB of its own memory" if g["Bytes"] else "Shares the PC's memory"))
    if sticks := d["memory"]:
        sizes = [int(m["Capacity"]) / 2**30 for m in sticks]
        first = sticks[0]
        kind = MEMORY_TYPES.get(first["SMBIOSMemoryType"], "")
        layout = f"{len(sizes)} x {sizes[0]:.0f} GB" if len(set(sizes)) == 1 else " + ".join(f"{s:.0f} GB" for s in sizes)
        speed = f" at {first['ConfiguredClockSpeed']} MT/s" if first["ConfiguredClockSpeed"] else ""
        rows.append(("Memory (RAM)", f"{sum(sizes):.0f} GB {kind}".strip(),
                     f"{layout} {_clean(first['Manufacturer'])}".strip() + speed))
    for v in d["drive"]:
        kind = v["MediaType"] if v["MediaType"] in ("SSD", "HDD") else "drive"
        rows.append((f"Storage ({kind})" if kind != "drive" else "Storage", _clean(v["FriendlyName"]),
                     f"{_size(float(v['Size']))} {v['BusType']} {kind}"))
    return rows


def show_specs():
    """Spec sheet for the pages under "This computer"."""
    try:
        rows = read_specs()
    except Exception:  # never let a failed lookup take down the page
        st.caption("Windows didn't return this PC's specs. Reload the page to try again.")
        return
    with st.container(horizontal=True, gap="medium", key="specs"):
        for part, name, details in rows:
            with st.container(width=265, gap=None):
                st.caption(part)
                st.markdown(f"**{name}**")
                st.caption(details)
