import unittest

from chromeos_vm.why_machine import BIOS_START, RAM_END, WhyMachine
from chromeos_vm.why_pc import UnmappedMemory


class WhyMachineCompositionTests(unittest.TestCase):
    def test_machine_maps_conventional_ram_and_firmware_then_executes_reset_vector(self):
        firmware = bytearray(0x10000)
        firmware[0xFFF0:0xFFF4] = bytes.fromhex("B8 34 12 F4")  # MOV AX,1234; HLT
        machine = WhyMachine(bytes(firmware))

        self.assertEqual(machine.cpu.segs["CS"], 0xFFFF)
        self.assertEqual(machine.cpu.ip, 0)
        self.assertEqual(machine.bus.read8(0xFFFF0), 0xB8)
        self.assertEqual(machine.run(), 2)
        self.assertEqual(machine.cpu.regs["AX"], 0x1234)
        self.assertTrue(machine.cpu.halted)

    def test_machine_reset_preserves_ram_and_firmware(self):
        firmware = bytearray(0x10000)
        firmware[0xFFF0:0xFFF1] = b"\xF4"
        machine = WhyMachine(bytes(firmware))
        machine.bus.write8(0x500, 0xA5)
        machine.cpu.regs["AX"] = 0xBEEF
        machine.run()
        machine.reset()

        self.assertEqual(machine.bus.read8(0x500), 0xA5)
        self.assertEqual(machine.bus.read8(0xFFFF0), 0xF4)
        self.assertEqual(machine.cpu.regs["AX"], 0)
        self.assertEqual((machine.cpu.segs["CS"], machine.cpu.ip), (0xFFFF, 0))

    def test_unimplemented_memory_holes_remain_unmapped(self):
        machine = WhyMachine(b"\x90")
        with self.assertRaises(UnmappedMemory):
            machine.bus.read8(RAM_END)
        with self.assertRaises(UnmappedMemory):
            machine.bus.read8(BIOS_START - 1)

    def test_firmware_size_is_validated(self):
        with self.assertRaises(ValueError):
            WhyMachine(b"")
        with self.assertRaises(ValueError):
            WhyMachine(bytes(0x10001))


if __name__ == "__main__":
    unittest.main()
