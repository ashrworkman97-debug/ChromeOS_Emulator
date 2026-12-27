import unittest

from chromeos_vm.why_engine import (
    CF, OF, ZF, CPU8086, Memory, UnsupportedOpcode, WhyError,
)


class WhyMemoryTests(unittest.TestCase):
    def test_segmented_address_and_20_bit_wrap(self):
        memory = Memory()
        memory.write8(0xFFFF, 0x0010, 0xA5)
        self.assertEqual(memory.data[0], 0xA5)
        self.assertEqual(memory.read8(0xFFFF, 0x0010), 0xA5)

    def test_segment_base_and_offset_are_added_not_bitwise_ored(self):
        memory = Memory()
        memory.write8(0x1001, 0x0010, 0x5A)
        self.assertEqual(memory.data[0x10020], 0x5A)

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

    def test_reset_enters_8086_vector_and_executes_mapped_rom(self):
        from chromeos_vm.why_pc import MemoryBus, ROM, RAM, SegmentedMemoryAdapter

        bus = MemoryBus()
        bus.map_region(RAM(0, 0xF0000))
        firmware = bytearray(0x10000)
        firmware[0xFFF0:0xFFF4] = bytes.fromhex("B8 34 12 F4")
        bus.map_region(ROM(0xF0000, bytes(firmware)))

        cpu = CPU8086(memory=SegmentedMemoryAdapter(bus))
        cpu.regs["AX"] = 0xDEAD
        cpu.segs["DS"] = 0x1234
        cpu.flags = 0xFFFF
        cpu.reset()

        self.assertEqual(cpu.segs["CS"], 0xFFFF)
        self.assertEqual(cpu.ip, 0x0000)
        self.assertEqual(cpu.regs["AX"], 0)
        self.assertEqual(cpu.segs["DS"], 0)
        self.assertEqual(cpu.flags, 0x0002)
        self.assertEqual(bus.read8(0xFFFF0), 0xB8)
        self.assertEqual(cpu.run(), 2)
        self.assertEqual(cpu.regs["AX"], 0x1234)
        self.assertTrue(cpu.halted)
        self.assertEqual(bus.read8(0xFFFF0), 0xB8)  # reset did not erase ROM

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

    def test_direct_address_mov_word(self):
        cpu = self.cpu_with(bytes.fromhex(
            "B8 34 12 89 06 00 02 8B 06 00 02 F4"
        ))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0x1234)
        self.assertEqual(cpu.memory.read16(0, 0x0200), 0x1234)

    def test_bx_based_memory_operands(self):
        cpu = self.cpu_with(bytes.fromhex(
            "BB 00 02 B8 EF BE 89 07 B8 00 00 8B 07 F4"
        ))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0xBEEF)
        self.assertEqual(cpu.memory.read16(0, 0x0200), 0xBEEF)

    def test_bp_address_uses_ss_and_signed_disp8(self):
        cpu = self.cpu_with(bytes.fromhex(
            "B8 5A A5 89 42 02 8B 42 02 F4"
        ))
        cpu.segs["SS"] = 0x100
        cpu.regs["BP"] = 0x20
        cpu.regs["SI"] = 4
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0xA55A)
        self.assertEqual(cpu.memory.read16(0x100, 0x26), 0xA55A)

    def test_byte_mov_and_add_memory(self):
        cpu = self.cpu_with(bytes.fromhex(
            "BB 00 02 B0 FF 88 07 B0 01 00 07 8A 07 F4"
        ))
        cpu.run()
        self.assertEqual(cpu.regs["AX"] & 0xFF, 0)
        self.assertTrue(cpu.flags & CF)
        self.assertEqual(cpu.memory.read8(0, 0x0200), 0)

    def test_memory_cmp_does_not_write_operand(self):
        cpu = self.cpu_with(bytes.fromhex(
            "BB 00 02 B8 34 12 89 07 B8 34 12 39 07 F4"
        ))
        cpu.run()
        self.assertTrue(cpu.flags & ZF)
        self.assertEqual(cpu.memory.read16(0, 0x0200), 0x1234)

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


class WhyPrefixAndImmediateTests(unittest.TestCase):
    def test_segment_override_selects_es_for_one_memory_instruction(self):
        cpu = CPU8086()
        cpu.segs["DS"] = 0x100
        cpu.segs["ES"] = 0x200
        cpu.regs["BX"] = 0x10
        cpu.memory.write16(0x100, 0x10, 0x1111)
        cpu.memory.write16(0x200, 0x10, 0x2222)
        cpu.load_program(bytes.fromhex("26 8B 07 89 C1 8B 07 F4"))
        cpu.run()
        self.assertEqual(cpu.regs["CX"], 0x2222)
        # The prefix applied to the first MOV only; the next reads DS.
        self.assertEqual(cpu.regs["AX"], 0x1111)

    def test_group1_add_and_sign_extended_sub_immediates(self):
        cpu = CPU8086()
        cpu.load_program(bytes.fromhex("B8 05 00 83 C0 03 83 E8 FF F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 9)

    def test_group1_cmp_byte_immediate_does_not_write(self):
        cpu = CPU8086()
        cpu.load_program(bytes.fromhex("B0 7F 80 F8 7F F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"] & 0xFF, 0x7F)
        self.assertTrue(cpu.flags & ZF)

    def test_group1_logic_immediates(self):
        cpu = CPU8086()
        cpu.load_program(bytes.fromhex("B8 F0 00 81 E0 0F 00 81 F0 05 00 F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 5)

    def test_group1_memory_immediate_write(self):
        cpu = CPU8086()
        cpu.regs["BX"] = 0x300
        cpu.memory.write8(0, 0x300, 0x10)
        cpu.load_program(bytes.fromhex("80 07 05 F4"))  # ADD byte [BX],5
        cpu.run()
        self.assertEqual(cpu.memory.read8(0, 0x300), 0x15)


class WhyImmediateEncodingTests(unittest.TestCase):
    def test_group1_displacement_precedes_immediate_in_encoding(self):
        cpu = CPU8086()
        cpu.regs["BX"] = 0x300
        cpu.memory.write8(0, 0x302, 0x10)
        cpu.load_program(bytes.fromhex("80 47 02 05 F4"))  # ADD byte [BX+2],5
        cpu.run()
        self.assertEqual(cpu.memory.read8(0, 0x302), 0x15)

    def test_adc_propagates_carry_out(self):
        cpu = CPU8086()
        cpu.flags |= CF
        cpu.load_program(bytes.fromhex("B0 FF 80 D0 00 F4"))  # ADC AL,0
        cpu.run()
        self.assertEqual(cpu.regs["AX"] & 0xFF, 0)
        self.assertTrue(cpu.flags & CF)
        self.assertTrue(cpu.flags & ZF)

    def test_sbb_propagates_borrow(self):
        cpu = CPU8086()
        cpu.flags |= CF
        cpu.load_program(bytes.fromhex("B0 00 80 D8 00 F4"))  # SBB AL,0
        cpu.run()
        self.assertEqual(cpu.regs["AX"] & 0xFF, 0xFF)
        self.assertTrue(cpu.flags & CF)

    def test_adc_signed_overflow(self):
        cpu = CPU8086()
        cpu.flags |= CF
        cpu.load_program(bytes.fromhex("B0 7F 80 D0 00 F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"] & 0xFF, 0x80)
        self.assertTrue(cpu.flags & OF)


class WhyMemoryDestinationRegressionTests(unittest.TestCase):
    def test_add_byte_memory_disp8_does_not_consume_next_opcode(self):
        cpu = CPU8086()
        cpu.regs["BX"] = 0x300
        cpu._set_reg8(0, 5)
        cpu.memory.write8(0, 0x302, 7)
        # ADD byte [BX+2],AL ; MOV AH,0x42 ; HLT
        cpu.load_program(bytes.fromhex("00 40 02 B4 42 F4"))
        cpu.run()
        self.assertEqual(cpu.memory.read8(0, 0x302), 12)
        self.assertEqual(cpu._get_reg8(4), 0x42)
        self.assertTrue(cpu.halted)

    def test_add_word_memory_disp16_does_not_consume_next_opcode(self):
        cpu = CPU8086()
        cpu.regs["BX"] = 0x100
        cpu.regs["AX"] = 0x0102
        cpu.memory.write16(0, 0x120, 0x0203)
        # ADD word [BX+0x20],AX ; MOV DX,0xBEEF ; HLT
        cpu.load_program(bytes.fromhex("01 87 20 00 BA EF BE F4"))
        cpu.run()
        self.assertEqual(cpu.memory.read16(0, 0x120), 0x0305)
        self.assertEqual(cpu.regs["DX"], 0xBEEF)
        self.assertTrue(cpu.halted)

    def test_sub_memory_disp8_with_segment_override(self):
        cpu = CPU8086()
        cpu.segs["DS"] = 0x100
        cpu.segs["ES"] = 0x200
        cpu.regs["BX"] = 0x10
        cpu._set_reg8(0, 3)
        cpu.memory.write8(0x200, 0x12, 10)
        cpu.load_program(bytes.fromhex("26 28 40 02 B4 77 F4"))
        cpu.run()
        self.assertEqual(cpu.memory.read8(0x200, 0x12), 7)
        self.assertEqual(cpu._get_reg8(4), 0x77)


class WhyAccumulatorImmediateTests(unittest.TestCase):
    def test_byte_accumulator_immediate_alu_family(self):
        # AL=0x81: OR 0x02 -> 0x83; AND 0x0F -> 0x03;
        # XOR 0x01 -> 0x02; SUB 0x01 -> 0x01; CMP 0x01 -> ZF.
        cpu = CPU8086()
        cpu.load_program(bytes.fromhex(
            "B0 81 0C 02 24 0F 34 01 2C 01 3C 01 F4"
        ))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0x0001)
        self.assertTrue(cpu.flags & ZF)

    def test_word_accumulator_immediate_or_and_xor(self):
        cpu = CPU8086()
        cpu.load_program(bytes.fromhex(
            "B8 F0 00 0D 0F 00 25 03 00 35 01 00 F4"
        ))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0x0002)

    def test_accumulator_adc_and_sbb_consume_carry(self):
        cpu = CPU8086()
        cpu.flags |= CF
        cpu.load_program(bytes.fromhex("B0 00 14 00 1C 00 F4"))
        cpu.run()
        # ADC: 0 + 0 + 1 = 1; SBB: 1 - 0 - 0 = 1.
        self.assertEqual(cpu.regs["AX"] & 0xFF, 1)


class WhyStringInstructionTests(unittest.TestCase):
    def test_rep_movsb_copies_cx_bytes_and_updates_indices(self):
        cpu = CPU8086()
        cpu.segs["DS"] = 0x100
        cpu.segs["ES"] = 0x200
        cpu.regs.update({"SI": 0x10, "DI": 0x20, "CX": 3})
        cpu.memory.data[0x1010:0x1013] = b"abc"
        cpu.load_program(bytes.fromhex("F3 A4 F4"))
        cpu.run()
        self.assertEqual(cpu.memory.data[0x2020:0x2023], b"abc")
        self.assertEqual((cpu.regs["SI"], cpu.regs["DI"], cpu.regs["CX"]),
                         (0x13, 0x23, 0))
        self.assertTrue(cpu.halted)

    def test_rep_stosb_fills_es_destination_with_al(self):
        cpu = CPU8086()
        cpu.segs["ES"] = 0x300
        cpu.regs.update({"DI": 0x40, "CX": 4})
        cpu._set_reg8(0, 0x5A)
        cpu.load_program(bytes.fromhex("F3 AA F4"))
        cpu.run()
        self.assertEqual(cpu.memory.data[0x3040:0x3044], b"ZZZZ")
        self.assertEqual(cpu.regs["DI"], 0x44)
        self.assertEqual(cpu.regs["CX"], 0)

    def test_lodsw_reads_source_segment_override(self):
        cpu = CPU8086()
        cpu.segs["DS"] = 0x100
        cpu.segs["ES"] = 0x200
        cpu.regs["SI"] = 0x10
        cpu.memory.write16(0x100, 0x10, 0x1111)
        cpu.memory.write16(0x200, 0x10, 0xBEEF)
        cpu.load_program(bytes.fromhex("26 AD F4"))
        cpu.run()
        self.assertEqual(cpu.regs["AX"], 0xBEEF)
        self.assertEqual(cpu.regs["SI"], 0x12)

    def test_repe_cmpsb_stops_on_first_mismatch(self):
        cpu = CPU8086()
        cpu.segs["DS"] = 0x100
        cpu.segs["ES"] = 0x200
        cpu.regs.update({"SI": 0x10, "DI": 0x20, "CX": 4})
        cpu.memory.data[0x1010:0x1014] = b"abXd"
        cpu.memory.data[0x2020:0x2024] = b"abYd"
        cpu.load_program(bytes.fromhex("F3 A6 F4"))
        cpu.run()
        self.assertEqual(cpu.regs["CX"], 1)
        self.assertEqual((cpu.regs["SI"], cpu.regs["DI"]), (0x13, 0x23))
        self.assertFalse(cpu.flags & ZF)

    def test_repne_scasb_stops_when_al_matches(self):
        cpu = CPU8086()
        cpu.segs["ES"] = 0x200
        cpu.regs.update({"DI": 0x10, "CX": 4})
        cpu._set_reg8(0, ord("x"))
        cpu.memory.data[0x2010:0x2014] = b"abxd"
        cpu.load_program(bytes.fromhex("F2 AE F4"))
        cpu.run()
        self.assertEqual(cpu.regs["CX"], 1)
        self.assertEqual(cpu.regs["DI"], 0x13)
        self.assertTrue(cpu.flags & ZF)

    def test_direction_flag_makes_movsw_walk_backwards(self):
        cpu = CPU8086()
        cpu.segs["DS"] = 0x100
        cpu.segs["ES"] = 0x200
        cpu.regs.update({"SI": 0x22, "DI": 0x42, "CX": 2})
        cpu.memory.write16(0x100, 0x22, 0x1234)
        cpu.memory.write16(0x100, 0x20, 0x5678)
        cpu.load_program(bytes.fromhex("FD F3 A5 F4"))
        cpu.run()
        self.assertEqual(cpu.memory.read16(0x200, 0x42), 0x1234)
        self.assertEqual(cpu.memory.read16(0x200, 0x40), 0x5678)
        self.assertEqual((cpu.regs["SI"], cpu.regs["DI"]), (0x1E, 0x3E))

    def test_zero_count_rep_does_not_touch_memory_or_indices(self):
        cpu = CPU8086()
        cpu.regs.update({"SI": 0x10, "DI": 0x20, "CX": 0})
        cpu.memory.write8(0, 0x10, 0xAA)
        cpu.load_program(bytes.fromhex("F3 A4 F4"))
        cpu.run()
        self.assertEqual(cpu.memory.read8(0, 0x20), 0)
        self.assertEqual((cpu.regs["SI"], cpu.regs["DI"], cpu.regs["CX"]),
                         (0x10, 0x20, 0))



if __name__ == "__main__":
    unittest.main()
