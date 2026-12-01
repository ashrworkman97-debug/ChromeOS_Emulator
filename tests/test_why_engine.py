import unittest

from chromeos_vm.why_engine import (
    CF, ZF, CPU8086, Memory, UnsupportedOpcode, WhyError,
)


class WhyMemoryTests(unittest.TestCase):
    def test_segmented_address_and_20_bit_wrap(self):
        memory = Memory()
        memory.write8(0xFFFF, 0x0010, 0xA5)
        self.assertEqual(memory.data[0], 0xA5)
        self.assertEqual(memory.read8(0xFFFF, 0x0010), 0xA5)

    def test_words_are_little_endian(self):
        memory = Memory()
        memory.write16(0x1000, 0x20, 0xBEEF)
        self.assertEqual(memory.read8(0x1000, 0x20), 0xEF)
        self.assertEqual(memory.read16(0x1000, 0x20), 0xBEEF)


class WhyCpuTests(unittest.TestCase):
    def cpu_with(self, code):
        cpu = CPU8086()
        cpu.load_program(code)
        return cpu

    def test_mov_add_cmp_and_halt(self):
        cpu = self.cpu_with(bytes.fromhex("B8 02 00 05 03 00 3D 05 00 F4"))
        self.assertEqual(cpu.run(), 4)
        self.assertEqual(cpu.regs["AX"], 5)
        self.assertTrue(cpu.flags & ZF)
        self.assertTrue(cpu.halted)

    def test_byte_register_aliases_preserve_other_half(self):
        cpu = self.cpu_with(bytes.fromhex("B8 34 12 B4 AB B0 CD F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0xABCD)

    def test_short_conditional_branch(self):
        # AX=0; CMP AX,0 sets ZF; JZ skips MOV AX,1.
        cpu = self.cpu_with(bytes.fromhex("B8 00 00 3D 00 00 74 03 B8 01 00 F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0)

    def test_register_mov_and_xor(self):
        cpu = self.cpu_with(bytes.fromhex("B8 34 12 89 C3 31 D8 F4"))
        cpu.run()
        self.assertEqual(cpu.regs["BX"], 0x1234)
        self.assertEqual(cpu.regs["AX"], 0)
        self.assertTrue(cpu.flags & ZF)

    def test_stack_push_pop(self):
        cpu = self.cpu_with(bytes.fromhex("BC 00 80 B8 34 12 50 B8 00 00 5B F4"))
        cpu.run()
        self.assertEqual(cpu.regs["BX"], 0x1234)
        self.assertEqual(cpu.regs["SP"], 0x8000)

    def test_call_and_return(self):
        # CALL +3 reaches MOV AX,0x1234; RET returns to HLT.
        cpu = self.cpu_with(bytes.fromhex("E8 03 00 F4 90 90 B8 34 12 C3"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0x1234)
        self.assertTrue(cpu.halted)

    def test_inc_preserves_carry(self):
        cpu = self.cpu_with(bytes.fromhex("B8 FF FF 05 01 00 40 F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 1)
        self.assertTrue(cpu.flags & CF)

    def test_unimplemented_memory_addressing_is_explicit(self):
        cpu = self.cpu_with(bytes.fromhex("8B 06 00 00"))
        with self.assertRaises(WhyError):
            cpu.step()

    def test_unknown_opcode_is_reported_with_location(self):
        cpu = self.cpu_with(bytes.fromhex("0F"))
        with self.assertRaises(UnsupportedOpcode) as caught:
            cpu.step()
        self.assertEqual(caught.exception.cs, 0)
        self.assertEqual(caught.exception.ip, 0x7C00)

    def test_interrupts_require_explicit_firmware_hook(self):
        cpu = self.cpu_with(bytes.fromhex("CD 10"))
        with self.assertRaises(WhyError):
            cpu.step()
        self.assertEqual(cpu.ip, 0x7C00)


if __name__ == "__main__":
    unittest.main()
