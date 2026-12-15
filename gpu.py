"""Read-only NVIDIA GPU telemetry through the Linux NVML driver library."""

from concurrent.futures import ThreadPoolExecutor
import ctypes as ct
from dataclasses import dataclass


_OK = 0
_NOT_FOUND = 6
_INSUFFICIENT_SIZE = 7
_UNAVAILABLE_UINT = ct.c_uint(-1).value
_UNAVAILABLE_ULL = ct.c_ulonglong(-1).value
_MEMORY_TEMPERATURE = 82
_UNKNOWN_PSTATE = 32
_MAX_NVLINKS = 18
_UINT_PTR = ct.POINTER(ct.c_uint)

# Active clock event / throttle reason bits worth surfacing (ignore idle/app/display).
_THROTTLE_FLAGS = (
    (0x004, "PWR"),  # SwPowerCap
    (0x008, "HWS"),  # HwSlowdown
    (0x020, "THM"),  # SwThermalSlowdown
    (0x040, "HWT"),  # HwThermalSlowdown
    (0x080, "HWP"),  # HwPowerBrakeSlowdown
)

# NVML enum selectors, or None for getters with no selector.
_SCALARS = (
    ("core", "Temperature", 0),      # NVML_TEMPERATURE_GPU
    ("clock", "ClockInfo", 0),       # NVML_CLOCK_GRAPHICS
    ("sm_clock", "ClockInfo", 1),    # NVML_CLOCK_SM
    ("mclock", "ClockInfo", 2),      # NVML_CLOCK_MEM
    ("max_clock", "MaxClockInfo", 0),
    ("max_sm_clock", "MaxClockInfo", 1),
    ("max_mclock", "MaxClockInfo", 2),
    ("fan", "FanSpeed", None),
    ("watts", "PowerUsage", None),
    ("limit", "EnforcedPowerLimit", None),
    ("gen", "CurrPcieLinkGeneration", None),
    ("width", "CurrPcieLinkWidth", None),
    ("rx", "PcieThroughput", 1),     # NVML_PCIE_UTIL_RX_BYTES
    ("tx", "PcieThroughput", 0),     # NVML_PCIE_UTIL_TX_BYTES
)


class _PciInfo(ct.Structure):
    _fields_ = [
        ("legacy_bus", ct.c_char * 16),
        ("domain", ct.c_uint),
        ("bus", ct.c_uint),
        ("device", ct.c_uint),
        ("device_id", ct.c_uint),
        ("subsystem_id", ct.c_uint),
        ("bus_id", ct.c_char * 32),
    ]


class _Utilization(ct.Structure):
    _fields_ = [("gpu", ct.c_uint), ("memory", ct.c_uint)]


class _Memory(ct.Structure):
    _fields_ = [
        ("version", ct.c_uint),
        ("total", ct.c_ulonglong),
        ("reserved", ct.c_ulonglong),
        ("free", ct.c_ulonglong),
        ("used", ct.c_ulonglong),
    ]


class _FieldData(ct.Union):
    # NVML value type codes match this field ordering.
    _fields_ = [
        ("double", ct.c_double),
        ("uint", ct.c_uint),
        ("ulong", ct.c_ulong),
        ("ull", ct.c_ulonglong),
        ("ll", ct.c_longlong),
        ("int", ct.c_int),
        ("ushort", ct.c_ushort),
    ]


class _FieldValue(ct.Structure):
    _fields_ = [
        ("field_id", ct.c_uint),
        ("scope_id", ct.c_uint),
        ("timestamp", ct.c_longlong),
        ("latency_us", ct.c_longlong),
        ("value_type", ct.c_int),
        ("status", ct.c_int),
        ("value", _FieldData),
    ]


class _Process(ct.Structure):
    _fields_ = [
        ("pid", ct.c_uint),
        ("used", ct.c_ulonglong),
        ("gpu_instance", ct.c_uint),
        ("compute_instance", ct.c_uint),
    ]


class _ProcessSample(ct.Structure):
    _fields_ = [
        ("pid", ct.c_uint),
        ("timestamp", ct.c_ulonglong),
        ("gpu", ct.c_uint),
        ("mem", ct.c_uint),
        ("enc", ct.c_uint),
        ("dec", ct.c_uint),
    ]


class _FanRpm(ct.Structure):
    _fields_ = [("version", ct.c_uint), ("fan", ct.c_uint), ("speed", ct.c_uint)]


@dataclass
class _Device:
    handle: int
    index: int
    uuid: str | None
    bus: str | None
    name: str | None
    nvlink: int = 0
    nvlink_peers: tuple[int, ...] = ()
    nvlink_switch: bool = False
    max_gen: int | None = None
    max_width: int | None = None
    temp_shut: int | None = None
    temp_slow: int | None = None
    last_process_sample: int = 0


def _read_array(record_type, query):
    """Return (rows_list_or_None, final_nvml_status)."""
    count = ct.c_uint()
    rows = None
    status = -1
    for _ in range(4):
        status = query(ct.byref(count), rows)
        if status == _OK:
            if count.value == 0:
                return [], status
            if rows is not None and count.value <= len(rows):
                return rows[:count.value], status
            return None, status
        if status != _INSUFFICIENT_SIZE:
            return None, status
        size = max(count.value, len(rows) if rows is not None else 0) + 8
        rows = (record_type * size)()
        count.value = size
    return None, status


def _percent(value):
    return value if 0 <= value <= 100 else None


def decode_throttle(mask):
    return [label for bit, label in _THROTTLE_FLAGS if mask & bit]


class Nvidia:
    """Read-only NVML session. Release it with close()."""

    def __init__(self):
        self._lib = ct.CDLL("libnvidia-ml.so.1")
        init = self._bind("nvmlInit_v2", required=True)
        self._shutdown = self._bind("nvmlShutdown", required=True)
        count_fn = self._bind("nvmlDeviceGetCount_v2", _UINT_PTR, required=True)
        handle_fn = self._bind(
            "nvmlDeviceGetHandleByIndex_v2", ct.c_uint, ct.POINTER(ct.c_void_p), required=True,
        )
        self._error_string = self._bind("nvmlErrorString", ct.c_int, result=ct.c_char_p)
        name_fn = self._device_getter("Name", ct.POINTER(ct.c_char), ct.c_uint)
        uuid_fn = self._device_getter("UUID", ct.POINTER(ct.c_char), ct.c_uint)
        pci_fn = self._device_getter("PciInfo_v3", ct.POINTER(_PciInfo))
        max_gen_fn = self._device_getter("MaxPcieLinkGeneration", _UINT_PTR)
        max_width_fn = self._device_getter("MaxPcieLinkWidth", _UINT_PTR)
        nvlink_fn = self._device_getter("NvLinkState", ct.c_uint, _UINT_PTR)
        nvlink_peer_fn = self._device_getter("NvLinkRemotePciInfo_v2", ct.c_uint, ct.POINTER(_PciInfo))
        thresh_fn = self._device_getter("TemperatureThreshold", ct.c_int, _UINT_PTR)

        self._get_utilization = self._device_getter("UtilizationRates", ct.POINTER(_Utilization))
        self._get_memory = self._device_getter("MemoryInfo_v2", ct.POINTER(_Memory))
        self._get_field = self._device_getter("FieldValues", ct.c_int, ct.POINTER(_FieldValue))
        self._get_pstate = self._device_getter("PerformanceState", ct.POINTER(ct.c_int))
        self._get_throttle = (
            self._device_getter("CurrentClocksEventReasons", ct.POINTER(ct.c_ulonglong))
            or self._device_getter("CurrentClocksThrottleReasons", ct.POINTER(ct.c_ulonglong))
        )
        self._get_fan_rpm = self._device_getter("FanSpeedRPM", ct.POINTER(_FanRpm))
        self._get_encoder = self._device_getter("EncoderUtilization", _UINT_PTR, _UINT_PTR)
        self._get_decoder = self._device_getter("DecoderUtilization", _UINT_PTR, _UINT_PTR)
        self._get_compute = self._device_getter("ComputeRunningProcesses_v3", _UINT_PTR, ct.POINTER(_Process))
        self._get_graphics = self._device_getter("GraphicsRunningProcesses_v3", _UINT_PTR, ct.POINTER(_Process))
        self._get_process_usage = self._device_getter(
            "ProcessUtilization", ct.POINTER(_ProcessSample), _UINT_PTR, ct.c_ulonglong,
        )
        self._scalars = []
        for key, symbol, selector in _SCALARS:
            selectors = () if selector is None else (selector,)
            selector_types = () if selector is None else (ct.c_int,)
            query = self._device_getter(symbol, *selector_types, _UINT_PTR)
            self._scalars.append((key, query, selectors))

        self._require_success("nvmlInit_v2", init())
        self._closed = False
        self._devices = []
        try:
            count = ct.c_uint()
            self._require_success("nvmlDeviceGetCount_v2", count_fn(ct.byref(count)))
            raw_peers = []
            bus_to_index = {}
            for index in range(count.value):
                handle = ct.c_void_p()
                if handle_fn(index, ct.byref(handle)) != _OK or handle.value is None:
                    continue
                bus = self._bus(pci_fn, handle)
                if bus:
                    bus_to_index[bus] = index
                active_links = 0
                remote_buses = []
                if nvlink_fn:
                    for link in range(_MAX_NVLINKS):
                        state = ct.c_uint(0)
                        if nvlink_fn(handle, link, ct.byref(state)) == _OK and state.value == 1:
                            active_links += 1
                            if nvlink_peer_fn:
                                rpci = _PciInfo()
                                if nvlink_peer_fn(handle, link, ct.byref(rpci)) == _OK:
                                    rb = self._format_pci(rpci)
                                    if rb:
                                        remote_buses.append(rb)
                raw_peers.append(remote_buses)
                self._devices.append(_Device(
                    handle.value, index, self._text(uuid_fn, handle),
                    bus, self._text(name_fn, handle),
                    nvlink=active_links,
                    max_gen=self._uint(max_gen_fn, handle),
                    max_width=self._uint(max_width_fn, handle),
                    temp_shut=self._uint(thresh_fn, handle, 0),
                    temp_slow=self._uint(thresh_fn, handle, 1),
                ))
            for dev, remote_buses in zip(self._devices, raw_peers):
                peers = sorted({bus_to_index[rb] for rb in remote_buses if rb in bus_to_index and bus_to_index[rb] != dev.index})
                dev.nvlink_peers = tuple(peers)
                dev.nvlink_switch = any(rb not in bus_to_index for rb in remote_buses)
            self._pool = ThreadPoolExecutor(max_workers=min(16, max(1, len(self._devices))))
        except BaseException:
            self.close()
            raise

    def _bind(self, name, *args, required=False, result=ct.c_int):
        function = getattr(self._lib, name, None)
        if function is None:
            if required:
                raise RuntimeError(f"NVML function unavailable: {name}")
            return None
        function.argtypes = args
        function.restype = result
        return function

    def _device_getter(self, suffix, *args):
        return self._bind("nvmlDeviceGet" + suffix, ct.c_void_p, *args)

    def _require_success(self, operation, status):
        if status != _OK:
            message = self._error_string(status) if self._error_string else None
            detail = message.decode(errors="replace") if message else f"NVML error {status}"
            raise RuntimeError(f"{operation}: {detail}")

    @staticmethod
    def _text(query, handle):
        buffer = ct.create_string_buffer(128)
        if query and query(handle, buffer, len(buffer)) == _OK and buffer.value:
            return buffer.value.decode(errors="replace")
        return None

    @staticmethod
    def _format_pci(pci):
        _, separator, location = (pci.bus_id or pci.legacy_bus).partition(b":")
        if separator:
            return f"{pci.domain:04x}:{location.decode().lower()}"
        return None

    @classmethod
    def _bus(cls, query, handle):
        pci = _PciInfo()
        if query and query(handle, ct.byref(pci)) == _OK:
            return cls._format_pci(pci)
        return None

    def close(self):
        if not self._closed:
            self._closed = True
            if hasattr(self, "_pool"):
                self._pool.shutdown(wait=True)
            self._shutdown()

    @staticmethod
    def _uint(query, handle, *selectors):
        value = ct.c_uint(_UNAVAILABLE_UINT)
        if query and query(handle, *selectors, ct.byref(value)) == _OK:
            if value.value != _UNAVAILABLE_UINT:
                return value.value
        return None

    @staticmethod
    def _engine(query, handle):
        value, period = ct.c_uint(_UNAVAILABLE_UINT), ct.c_uint()
        if query and query(handle, ct.byref(value), ct.byref(period)) == _OK:
            return _percent(value.value)
        return None

    def _junction(self, handle):
        field = _FieldValue(field_id=_MEMORY_TEMPERATURE)
        if self._get_field and self._get_field(handle, 1, ct.byref(field)) == _OK:
            if field.status == _OK and 0 <= field.value_type < len(_FieldData._fields_):
                member, _ = _FieldData._fields_[field.value_type]
                value = getattr(field.value, member)
                return value if 0 < value < 255 else None
        return None

    def _fan_rpm(self, handle):
        if not self._get_fan_rpm:
            return None
        info = _FanRpm(version=ct.sizeof(_FanRpm) | (1 << 24), fan=0)
        if self._get_fan_rpm(handle, ct.byref(info)) == _OK and info.speed != _UNAVAILABLE_UINT:
            return info.speed
        return None

    def _throttle(self, handle):
        if not self._get_throttle:
            return []
        mask = ct.c_ulonglong(0)
        if self._get_throttle(handle, ct.byref(mask)) == _OK:
            return decode_throttle(mask.value)
        return []

    def _process_samples(self, device, processes):
        """Query per-process utilization using NVML's own microsecond clock.

        Distinguishes idle processes (0%) when the API succeeds from missing
        telemetry (None) when NVML returns an error other than NOT_FOUND.
        """
        if not self._get_process_usage or not processes:
            return
        since = device.last_process_sample
        samples, status = _read_array(
            _ProcessSample,
            lambda count, rows: self._get_process_usage(device.handle, rows, count, since),
        )
        if status not in (_OK, _NOT_FOUND):
            return
        # Default every listed process to 0% when NVML accounting is healthy.
        for proc in processes.values():
            proc["gpu"] = proc["mem"] = proc["enc"] = proc["dec"] = 0
        if not samples:
            return
        max_ts = max((s.timestamp for s in samples if s.timestamp), default=0)
        if not max_ts:
            return
        # On the very first poll (since == 0), inspect only the most recent 1.5s
        # relative to NVML's own latest sample timestamp, avoiding wall-clock skew.
        floor = since if since else max(0, max_ts - 1_500_000)
        latest = {}
        for sample in samples:
            if sample.pid not in processes or sample.timestamp <= floor:
                continue
            current = latest.get(sample.pid)
            if current is None or sample.timestamp > current.timestamp:
                latest[sample.pid] = sample
        device.last_process_sample = max(device.last_process_sample, max_ts)
        for pid, sample in latest.items():
            for key in ("gpu", "mem", "enc", "dec"):
                val = _percent(getattr(sample, key))
                processes[pid][key] = val if val is not None else 0

    def _processes(self, device):
        processes = {}
        sources = 0
        for kind, query in (("C", self._get_compute), ("G", self._get_graphics)):
            if not query:
                continue
            rows, _ = _read_array(_Process, lambda count, data: query(device.handle, count, data))
            if rows is None:
                continue
            sources += 1
            for process in rows:
                if not process.pid:
                    continue
                row = processes.setdefault(process.pid, {
                    "pid": process.pid, "type": kind, "used": None,
                    "gpu": None, "mem": None, "enc": None, "dec": None,
                })
                if row["type"] != kind:
                    row["type"] = "C+G"
                if process.used != _UNAVAILABLE_ULL:
                    row["used"] = max(row["used"] or 0, process.used)
        self._process_samples(device, processes)
        return list(processes.values()) if sources else None, sources < 2

    def sample(self):
        if self._closed:
            return []
        return list(self._pool.map(self._sample_device, self._devices))

    def _sample_device(self, device):
        handle = device.handle
        row = {
            "index": device.index, "uuid": device.uuid, "bus": device.bus, "name": device.name,
            "nvlink": device.nvlink, "nvlink_peers": list(device.nvlink_peers),
            "nvlink_switch": device.nvlink_switch,
            "max_gen": device.max_gen, "max_width": device.max_width,
            "temp_shut": device.temp_shut, "temp_slow": device.temp_slow,
            "gpu": None, "mem": None, "used": None, "total": None, "free": None, "pstate": None,
            "hotspot": None, "source": None,
        }
        for key, query, selectors in self._scalars:
            row[key] = self._uint(query, handle, *selectors)
        if row["sm_clock"] is not None and row["sm_clock"] > (row["clock"] or 0):
            row["clock"], row["max_clock"] = row["sm_clock"], row["max_sm_clock"]
        for key in ("watts", "limit"):
            if row[key] is not None:
                row[key] /= 1000
        util = _Utilization(_UNAVAILABLE_UINT, _UNAVAILABLE_UINT)
        if self._get_utilization and self._get_utilization(handle, ct.byref(util)) == _OK:
            row["gpu"], row["mem"] = _percent(util.gpu), _percent(util.memory)
        memory = _Memory(version=ct.sizeof(_Memory) | (2 << 24))
        if self._get_memory and self._get_memory(handle, ct.byref(memory)) == _OK:
            row["used"], row["total"], row["free"] = memory.used, memory.total, memory.free
        state = ct.c_int(_UNKNOWN_PSTATE)
        if self._get_pstate and self._get_pstate(handle, ct.byref(state)) == _OK:
            row["pstate"] = state.value if state.value != _UNKNOWN_PSTATE else None
        row["procs"], row["incomplete"] = self._processes(device)
        row["throttle"] = self._throttle(handle)
        row["fan_rpm"] = self._fan_rpm(handle)
        junction = self._junction(handle)
        row.update(
            junction=junction,
            source="NVML" if junction is not None else None,
            enc=self._engine(self._get_encoder, handle),
            dec=self._engine(self._get_decoder, handle),
        )
        return row
