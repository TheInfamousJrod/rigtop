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
NVAPI_GPU_THERMAL_SENSORS_INFO = 0x0BC8163D
NVAPI_GPU_THERMAL_SENSORS_STATUS = 0x65FE3AAD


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
        self.lib = c.CDLL("libnvidia-api.so.1")
        query = self.lib.nvapi_QueryInterface
        query.restype = Handle
        query.argtypes = [U32]

        def resolve(key, *args):
            address = query(key)
            if not address:
                raise RuntimeError("NvAPI thermal interface unavailable")
            return c.CFUNCTYPE(c.c_int, *args)(address)

        init = resolve(NVAPI_INITIALIZE)
        self._unload = resolve(NVAPI_UNLOAD)
        enumerate_gpus = resolve(NVAPI_ENUM_PHYSICAL_GPUS, c.POINTER(Handle), c.POINTER(U32))
        get_bus = resolve(NVAPI_GPU_GET_BUS_ID, Handle, c.POINTER(U32))
        get_info = resolve(NVAPI_GPU_THERMAL_SENSORS_INFO, Handle, c.POINTER(ChannelInfo))
        self.status = resolve(NVAPI_GPU_THERMAL_SENSORS_STATUS, Handle, c.POINTER(Status))

        if init():
            raise RuntimeError("NvAPI initialization failed")
        handles, count = (Handle * 64)(), U32()
        if enumerate_gpus(handles, c.byref(count)):
            self.close()
            raise RuntimeError("NvAPI enumeration failed")

        self.channels = {}
        seen = set()
        for handle in handles[:count.value]:
            number = U32()
            if get_bus(handle, c.byref(number)):
                continue
            bus = number.value
            # NvAPI supplies only an 8-bit bus number. Drop ambiguous matches
            # across PCI domains rather than attributing a sensor to the wrong card.
            if bus in seen:
                self.channels.pop(bus, None)
                continue
            seen.add(bus)
            info = ChannelInfo(version=(2 << 16) | c.sizeof(ChannelInfo))
            info.primary[:] = [255] * 5
            if get_info(handle, c.byref(info)):
                continue
            memory = valid_channel(info, MEMORY)
            hotspot = valid_channel(info, HOTSPOT)
            if memory is not None or hotspot is not None:
                self.channels[bus] = (handle, info.mask, memory, hotspot)

    def close(self):
        if not self._closed:
            self._closed = True
            if self._unload is not None:
                self._unload()

    def fill(self, cards):
        if self._closed:
            return

        def bus_of(card):
            try:
                return int(card["bus"].split(":")[-2], 16)
            except (AttributeError, ValueError, IndexError):
                return None

        counts = Counter(map(bus_of, cards))
        for card in cards:
            bus = bus_of(card)
            if counts[bus] != 1 or bus not in self.channels:
                continue
            handle, mask, memory, hotspot = self.channels[bus]
            data = Status(version=(2 << 16) | c.sizeof(Status), mask=mask)
            if self.status(handle, c.byref(data)):
                continue
            for key, index in (("junction", memory), ("hotspot", hotspot)):
                if index is None or card.get(key) is not None or not data.mask & (1 << index):
                    continue
                degrees = data.values[index] / 256
                if 0 < degrees < 255:  # 255 is the driver sentinel
                    card[key] = degrees
                    if key == "junction":
                        card["source"] = "NvAPI"
