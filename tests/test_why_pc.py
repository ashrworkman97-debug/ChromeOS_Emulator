import unittest

from chromeos_vm.why_pc import (
    IoBus, MappingError, MemoryBus, PortDevice, RAM, ROM, SegmentedMemoryAdapter, UnmappedMemory,
)


class MemoryBusTests(unittest.TestCase):
    def test_ram_read_write_and_little_endian_word(self):
        bus = MemoryBus()
        ram = RAM(0, 0x1000)
        bus.map_region(ram)
        bus.write16(0x20, 0xBEEF)
        self.assertEqual(bus.read16(0x20), 0xBEEF)
        self.assertEqual(ram.data[0x20:0x22], b"\xef\xbe")

    def test_rom_is_read_only(self):
        bus = MemoryBus()
        rom = ROM(0xF0000, b"\xEA\x00\x00\x00\xF0", size=0x10000)
        bus.map_region(rom)
        bus.write8(0xFFFF0, 0x00)
        self.assertEqual(bus.read8(0xFFFF0), 0xEA)
        self.assertEqual(rom.ignored_writes, 1)

    def test_unmapped_memory_faults(self):
        with self.assertRaises(UnmappedMemory):
            MemoryBus().read8(0x7C00)

    def test_overlapping_and_out_of_range_regions_rejected(self):
        bus = MemoryBus()
        bus.map_region(RAM(0, 0x100))
        with self.assertRaises(MappingError):
            bus.map_region(RAM(0x80, 0x100))
        with self.assertRaises(MappingError):
            bus.map_region(RAM(0xFFFF0, 0x1000))

    def test_trace_records_physical_accesses(self):
        bus = MemoryBus()
        bus.map_region(RAM(0, 16))
        bus.trace = []
        bus.write8(3, 0x123)
        self.assertEqual(bus.trace, [("write", 3, 0x23)])


class IoBusTests(unittest.TestCase):
    def test_registered_device_and_unclaimed_open_bus(self):
        state = bytearray(2)
        bus = IoBus()
        bus.register(PortDevice(
            start=0x3F8, size=2,
            read=lambda offset: state[offset],
            write=lambda offset, value: state.__setitem__(offset, value),
        ))
        bus.write8(0x3F9, 0xA5)
        self.assertEqual(bus.read8(0x3F9), 0xA5)
        self.assertEqual(bus.read8(0x1234), 0xFF)

    def test_port_ranges_cannot_overlap(self):
        bus = IoBus()
        bus.register(PortDevice(0x20, 2, lambda offset: 0, lambda offset, value: None))
        with self.assertRaises(MappingError):
            bus.register(PortDevice(0x21, 1, lambda offset: 0, lambda offset, value: None))

    def test_port_numbers_wrap_to_16_bits_and_trace(self):
        bus = IoBus()
        bus.trace = []
        bus.write8(0x10020, 0x1FF)
        self.assertEqual(bus.read8(0x10020), 0xFF)
        self.assertEqual(bus.trace, [("write", 0x20, 0xFF), ("read", 0x20, 0xFF)])




class SegmentedMemoryAdapterTests(unittest.TestCase):
    def test_cpu_executes_through_segmented_bus_adapter(self):
        from chromeos_vm.why_engine import CPU8086
        bus = MemoryBus()
        bus.map_region(RAM(0, 1 << 20))
        cpu = CPU8086(memory=SegmentedMemoryAdapter(bus))
        cpu.load_program(bytes.fromhex("B8 34 12 F4"), segment=0x100, offset=0x20)
        self.assertEqual(cpu.run(), 2)
        self.assertEqual(cpu.regs["AX"], 0x1234)
        self.assertEqual(bus.read8(0x1020), 0xB8)

    def test_segmented_access_wraps_at_twenty_bits(self):
        bus = MemoryBus()
        bus.map_region(RAM(0, 1 << 20))
        memory = SegmentedMemoryAdapter(bus)
        memory.write8(0xFFFF, 0x0010, 0xA5)
        self.assertEqual(bus.read8(0), 0xA5)

    def test_unmapped_cpu_access_raises_bus_fault(self):
        from chromeos_vm.why_engine import CPU8086
        bus = MemoryBus()
        bus.map_region(RAM(0, 0x1000))
        cpu = CPU8086(memory=SegmentedMemoryAdapter(bus))
        cpu.segs["CS"] = 0x100
        cpu.ip = 0
        with self.assertRaises(UnmappedMemory):
            cpu.step()


if __name__ == "__main__":
    unittest.main()
