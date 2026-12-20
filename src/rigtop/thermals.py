"""Optional GeForce memory and hotspot readings via user-mode NvAPI channels.

Uses read-only, undocumented NvAPI query IDs exposed by libnvidia-api.so.1 so
GeForce VRAM junction temperatures can be read without root or BAR0 MMIO.
See README.md for provenance and limits.
"""

from collections import Counter
import ctypes as c

U32, Handle = c.c_uint32, c.c_void_p
CHANNELS = 32
HOTSPOT, MEMORY = 1, 3  # primary-channel role slots, not sensor array indices

# NvAPI query interface IDs (CRC32 hashes of internal function names).
NVAPI_INITIALIZE = 0x0150E828
NVAPI_UNLOAD = 0xD22BDD7E
NVAPI_ENUM_PHYSICAL_GPUS = 0xE5AC921F
NVAPI_GPU_GET_BUS_ID = 0x1BE0B8E5
NVAPI_GPU_GET_BUS_SLOT_ID = 0x2A0A350F
NVAPI_GPU_THERMAL_SENSORS_INFO = 0x0BC8163D
NVAPI_GPU_THERMAL_SENSORS_STATUS = 0x65FE3AAD

_LIB_CANDIDATES = (
    "libnvidia-api.so.1",
    "/run/opengl-driver/lib/libnvidia-api.so.1",
)


def _load_nvapi():
    last_err = None
    for path in _LIB_CANDIDATES:
        try:
            return c.CDLL(path)
        except OSError as exc:
            last_err = exc
    raise last_err if last_err is not None else OSError("libnvidia-api.so.1 not found")


def _bus_slot_of(card):
    bus_txt = card.get("bus")
    if not bus_txt:
        return None
    try:
        parts = bus_txt.split(":")
        bus = int(parts[-2], 16)
        slot = int(parts[-1].split(".")[0], 16)
        return bus, slot
    except (AttributeError, ValueError, IndexError):
        return None


class ChannelInfo(c.Structure):
    _fields_ = [
        ("version", U32),
        ("mask", U32),
        ("reserved", c.c_byte * 32),
        ("descriptors", c.c_byte * (84 * CHANNELS)),
        ("primary", c.c_uint8 * 5),
    ]


class Status(c.Structure):
    _fields_ = [
        ("version", U32),
        ("mask", U32),
        ("reserved", c.c_byte * 32),
        ("values", c.c_int32 * CHANNELS),
    ]


def valid_channel(info, role):
    index = info.primary[role]
    if index < CHANNELS and info.mask & (1 << index) and index != info.primary[0]:
        return index
    return None


class MemoryChannels:
    def __init__(self):
        self._closed = False
        self._unload = None
        self.lib = _load_nvapi()
        query = self.lib.nvapi_QueryInterface
        query.restype = Handle
        query.argtypes = [U32]

        def resolve(key, *args, required=True):
            address = query(key)
            if not address:
                if required:
                    raise RuntimeError("NvAPI thermal interface unavailable")
                return None
            return c.CFUNCTYPE(c.c_int, *args)(address)

        init = resolve(NVAPI_INITIALIZE)
        self._unload = resolve(NVAPI_UNLOAD)
        enumerate_gpus = resolve(NVAPI_ENUM_PHYSICAL_GPUS, c.POINTER(Handle), c.POINTER(U32))
        get_bus = resolve(NVAPI_GPU_GET_BUS_ID, Handle, c.POINTER(U32))
        get_slot = resolve(NVAPI_GPU_GET_BUS_SLOT_ID, Handle, c.POINTER(U32), required=False)
        get_info = resolve(NVAPI_GPU_THERMAL_SENSORS_INFO, Handle, c.POINTER(ChannelInfo))
        self.status = resolve(NVAPI_GPU_THERMAL_SENSORS_STATUS, Handle, c.POINTER(Status))

        if init():
            raise RuntimeError("NvAPI initialization failed")
        handles, count = (Handle * 64)(), U32()
        if enumerate_gpus(handles, c.byref(count)):
            self.close()
            raise RuntimeError("NvAPI enumeration failed")

        self._handle_count = int(count.value)
        self._slot_matching = get_slot is not None
        self.channels = {}
        seen = set()
        for handle in handles[:count.value]:
            number = U32()
            if get_bus(handle, c.byref(number)):
                continue
            bus = int(number.value)
            if self._slot_matching:
                slot_val = U32()
                if get_slot(handle, c.byref(slot_val)) == 0:
                    key = (bus, int(slot_val.value))
                else:
                    # Drop back to bus-only matching if any GPU rejects GetBusSlotId.
                    self._slot_matching = False
                    key = bus
            else:
                key = bus
            # Guard against ambiguous PCI bus/slot collisions across domains
            # rather than attributing a sensor to the wrong GPU.
            if key in seen:
                self.channels.pop(key, None)
                continue
            seen.add(key)
            info = ChannelInfo(version=(2 << 16) | c.sizeof(ChannelInfo))
            info.primary[:] = [255] * 5
            if get_info(handle, c.byref(info)):
                continue
            memory = valid_channel(info, MEMORY)
            hotspot = valid_channel(info, HOTSPOT)
            if memory is not None or hotspot is not None:
                self.channels[key] = (handle, info.mask, memory, hotspot)

        # Normalize keys if GetBusSlotId succeeded on some handles and failed on others.
        if not self._slot_matching and any(isinstance(k, tuple) for k in self.channels):
            rebuilt = {}
            seen_bus = set()
            for k, val in self.channels.items():
                b = k[0] if isinstance(k, tuple) else k
                if b in seen_bus:
                    rebuilt.pop(b, None)
                    continue
                seen_bus.add(b)
                rebuilt[b] = val
            self.channels = rebuilt

    def diagnose(self):
        return {
            "available": not self._closed,
            "handles": self._handle_count,
            "matched_channels": len(self.channels),
            "slot_matching": self._slot_matching,
        }

    def close(self):
        if not self._closed:
            self._closed = True
            if self._unload is not None:
                self._unload()

    def fill(self, cards):
        if self._closed:
            return

        def key_of(card):
            bs = _bus_slot_of(card)
            if bs is None:
                return None
            return bs if self._slot_matching else bs[0]

        counts = Counter(map(key_of, cards))
        for card in cards:
            key = key_of(card)
            if counts[key] != 1 or key not in self.channels:
                continue
            handle, mask, memory, hotspot = self.channels[key]
            data = Status(version=(2 << 16) | c.sizeof(Status), mask=mask)
            if self.status(handle, c.byref(data)):
                continue
            for field, index in (("junction", memory), ("hotspot", hotspot)):
                if index is None or card.get(field) is not None or not data.mask & (1 << index):
                    continue
                degrees = data.values[index] / 256
                if 0 < degrees < 255:  # 255 is the driver sentinel
                    card[field] = degrees
                    if field == "junction":
                        card["source"] = "NvAPI"
