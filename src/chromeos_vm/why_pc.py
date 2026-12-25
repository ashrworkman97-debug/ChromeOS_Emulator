"""Physical memory and I/O bus primitives for Why Edition's PC skeleton.

These buses deliberately do not emulate devices. The machine must register
explicit regions/devices; unmapped memory faults and unclaimed I/O reads use
an observable, documented 0xFF open-bus policy.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

ADDRESS_SPACE = 1 << 20
IO_PORTS = 1 << 16


class BusError(Exception):
    """Base class for bus mapping and access errors."""


class MappingError(BusError):
    """Raised for invalid or overlapping mappings."""


class UnmappedMemory(BusError):
    """Raised when physical memory is accessed without a mapped region."""


@runtime_checkable
class MemoryRegion(Protocol):
    start: int
    size: int

    def read8(self, offset: int) -> int: ...
    def write8(self, offset: int, value: int) -> None: ...


class RAM:
    """Writable byte-addressable RAM region."""

    def __init__(self, start: int, size: int):
        if start < 0 or size < 1:
            raise ValueError("RAM start and size must be positive")
        self.start = start
        self.size = size
        self.data = bytearray(size)

    def read8(self, offset: int) -> int:
        return self.data[offset]

    def write8(self, offset: int, value: int) -> None:
        self.data[offset] = value & 0xFF


class ROM:
    """Immutable firmware region; writes are ignored and counted."""

    def __init__(self, start: int, image: bytes, size: int | None = None):
        if start < 0 or not image:
            raise ValueError("ROM needs a non-negative start and non-empty image")
        self.start = start
        self.size = len(image) if size is None else size
        if self.size < len(image) or self.size < 1:
            raise ValueError("ROM mapping cannot be smaller than its image")
        self.data = bytes(image) + bytes(self.size - len(image))
        self.ignored_writes = 0

    def read8(self, offset: int) -> int:
        return self.data[offset]

    def write8(self, offset: int, value: int) -> None:
        self.ignored_writes += 1


class MemoryBus:
    """20-bit physical memory decoder with explicit, non-overlapping regions."""

    def __init__(self, address_bits: int = 20):
        if not 1 <= address_bits <= 32:
            raise ValueError("address_bits must be between 1 and 32")
        self.address_bits = address_bits
        self.address_mask = (1 << address_bits) - 1
        self.regions: list[MemoryRegion] = []
        self.trace: list[tuple[str, int, int]] | None = None

    def map_region(self, region: MemoryRegion) -> None:
        start, size = region.start, region.size
        limit = self.address_mask + 1
        if start < 0 or size < 1 or start + size > limit:
            raise MappingError("memory region is outside the physical address space")
        end = start + size
        for current in self.regions:
            current_end = current.start + current.size
            if start < current_end and current.start < end:
                raise MappingError("memory regions may not overlap")
        self.regions.append(region)
        self.regions.sort(key=lambda item: item.start)

    def _region(self, address: int) -> tuple[MemoryRegion, int]:
        physical = address & self.address_mask
        for region in self.regions:
            if region.start <= physical < region.start + region.size:
                return region, physical - region.start
        raise UnmappedMemory(f"unmapped physical address {physical:#x}")

    def read8(self, address: int) -> int:
        region, offset = self._region(address)
        value = region.read8(offset) & 0xFF
        if self.trace is not None:
            self.trace.append(("read", address & self.address_mask, value))
        return value

    def write8(self, address: int, value: int) -> None:
        region, offset = self._region(address)
        value &= 0xFF
        region.write8(offset, value)
        if self.trace is not None:
            self.trace.append(("write", address & self.address_mask, value))

    def read16(self, address: int) -> int:
        lo = self.read8(address)
        hi = self.read8(address + 1)
        return lo | (hi << 8)

    def write16(self, address: int, value: int) -> None:
        self.write8(address, value)
        self.write8(address + 1, value >> 8)


@dataclass
class PortDevice:
    """A contiguous I/O port device with byte callbacks."""

    start: int
    size: int
    read: object
    write: object


class IoBus:
    """16-bit I/O port decoder; unclaimed reads return 0xFF and are traced."""

    def __init__(self):
        self.devices: list[PortDevice] = []
        self.trace: list[tuple[str, int, int]] | None = None

    def register(self, device: PortDevice) -> None:
        if device.start < 0 or device.size < 1 or device.start + device.size > IO_PORTS:
            raise MappingError("I/O device is outside the 16-bit port space")
        end = device.start + device.size
        for current in self.devices:
            if device.start < current.start + current.size and current.start < end:
                raise MappingError("I/O port ranges may not overlap")
        self.devices.append(device)
        self.devices.sort(key=lambda item: item.start)

    def _device(self, port: int) -> tuple[PortDevice, int] | None:
        port &= 0xFFFF
        for device in self.devices:
            if device.start <= port < device.start + device.size:
                return device, port - device.start
        return None

    def read8(self, port: int) -> int:
        port &= 0xFFFF
        match = self._device(port)
        value = 0xFF if match is None else int(match[0].read(match[1])) & 0xFF
        if self.trace is not None:
            self.trace.append(("read", port, value))
        return value

    def write8(self, port: int, value: int) -> None:
        port &= 0xFFFF
        value &= 0xFF
        match = self._device(port)
        if match is not None:
            match[0].write(match[1], value)
        if self.trace is not None:
            self.trace.append(("write", port, value))


class SegmentedMemoryAdapter:
    """Adapt CPU8086 segment:offset accesses to mapped physical memory."""

    def __init__(self, bus: MemoryBus):
        self.bus = bus

    @staticmethod
    def physical(segment: int, offset: int) -> int:
        return (((segment & 0xFFFF) << 4) + (offset & 0xFFFF)) & 0xFFFFF

    def read8(self, segment: int, offset: int) -> int:
        return self.bus.read8(self.physical(segment, offset))

    def write8(self, segment: int, offset: int, value: int) -> None:
        self.bus.write8(self.physical(segment, offset), value)

    def read16(self, segment: int, offset: int) -> int:
        lo = self.read8(segment, offset)
        hi = self.read8(segment, (offset + 1) & 0xFFFF)
        return lo | (hi << 8)

    def write16(self, segment: int, offset: int, value: int) -> None:
        self.write8(segment, offset, value)
        self.write8(segment, (offset + 1) & 0xFFFF, value >> 8)

    def load(self, physical_address: int, payload: bytes) -> None:
        if physical_address < 0 or physical_address + len(payload) > ADDRESS_SPACE:
            raise ValueError("program load crosses the 20-bit physical address space")
        for index, value in enumerate(payload):
            self.bus.write8(physical_address + index, value)
