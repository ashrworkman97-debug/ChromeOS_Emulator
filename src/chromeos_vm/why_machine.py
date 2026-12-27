"""Composition root for Why Edition's first reset-vector PC machine.

This is a deliberately incomplete 16-bit machine: conventional RAM, a
read-only 64 KiB firmware window, and the existing 8086 interpreter. Video,
option ROMs, I/O devices, interrupts, and boot media are not implemented.
"""
from __future__ import annotations

from chromeos_vm.why_engine import CPU8086
from chromeos_vm.why_pc import MemoryBus, RAM, ROM, SegmentedMemoryAdapter

RAM_END = 0xA0000
BIOS_START = 0xF0000
BIOS_SIZE = 0x10000


class WhyMachine:
    """Minimal composed machine that resets into an explicitly supplied ROM."""

    def __init__(self, firmware: bytes):
        if not isinstance(firmware, bytes) or not firmware:
            raise ValueError("firmware must be a non-empty bytes object")
        if len(firmware) > BIOS_SIZE:
            raise ValueError("firmware image cannot exceed the 64 KiB BIOS window")

        self.bus = MemoryBus(address_bits=20)
        self.ram = RAM(0, RAM_END)
        self.rom = ROM(BIOS_START, firmware, size=BIOS_SIZE)
        self.bus.map_region(self.ram)
        self.bus.map_region(self.rom)
        self.memory = SegmentedMemoryAdapter(self.bus)
        self.cpu = CPU8086(memory=self.memory)
        self.reset()

    def reset(self) -> None:
        """Reset the CPU while retaining RAM and the immutable firmware map."""
        self.cpu.reset()

    def run(self, max_instructions: int = 100_000) -> int:
        """Run a bounded number of CPU instructions and return the count."""
        if max_instructions < 0:
            raise ValueError("max_instructions cannot be negative")
        return self.cpu.run(max_instructions=max_instructions)
