"""Why Edition's original 16-bit x86 interpreter.

This is a deliberately small first milestone, not a complete PC or BIOS.
It implements a documented subset of 8086 real-mode instructions in Python
and has no dependency on an external emulator.
"""
from __future__ import annotations

from typing import Callable

MASK16 = 0xFFFF
MASK20 = 0xFFFFF

REG16 = ("AX", "CX", "DX", "BX", "SP", "BP", "SI", "DI")
SEGMENTS = ("ES", "CS", "SS", "DS")
BYTE_REGS = (
    ("AX", 0), ("CX", 0), ("DX", 0), ("BX", 0),
    ("AX", 8), ("CX", 8), ("DX", 8), ("BX", 8),
)

CF = 1 << 0
PF = 1 << 2
AF = 1 << 4
ZF = 1 << 6
SF = 1 << 7
TF = 1 << 8
IF = 1 << 9
DF = 1 << 10
OF = 1 << 11


class WhyError(Exception):
    """Base class for Why Edition CPU errors."""


class UnsupportedOpcode(WhyError):
    """Raised when the current instruction is outside the implemented subset."""

    def __init__(self, opcode: int, cs: int, ip: int):
        super().__init__(f"unsupported opcode {opcode:#04x} at {cs:04x}:{ip:04x}")
        self.opcode = opcode
        self.cs = cs
        self.ip = ip


class Memory:
    """A flat 1 MiB real-mode address space with 20-bit address wrapping."""

    def __init__(self, size: int = 1 << 20):
        if size != 1 << 20:
            raise ValueError("Why Edition currently requires exactly 1 MiB of memory")
        self.data = bytearray(size)

    @staticmethod
    def physical(segment: int, offset: int) -> int:
        return (((segment & MASK16) << 4) + (offset & MASK16)) & MASK20

    def read8(self, segment: int, offset: int) -> int:
        return self.data[self.physical(segment, offset)]

    def write8(self, segment: int, offset: int, value: int) -> None:
        self.data[self.physical(segment, offset)] = value & 0xFF

    def read16(self, segment: int, offset: int) -> int:
        lo = self.read8(segment, offset)
        hi = self.read8(segment, (offset + 1) & MASK16)
        return lo | (hi << 8)

    def write16(self, segment: int, offset: int, value: int) -> None:
        self.write8(segment, offset, value)
        self.write8(segment, (offset + 1) & MASK16, value >> 8)

    def load(self, physical_address: int, payload: bytes) -> None:
        start = physical_address & MASK20
        if start + len(payload) > len(self.data):
            raise ValueError("program load crosses the end of the 1 MiB memory")
        self.data[start:start + len(payload)] = payload


class CPU8086:
    """Small, testable 8086 real-mode interpreter.

    Implemented instructions include immediate/register MOV, 8086 16-bit
    effective-address forms for MOV and register/memory arithmetic, arithmetic
    immediates, stack/control-flow operations, and basic flag controls.
    BIOS, port I/O, prefixes, and peripherals remain outside this milestone.
    """

    def __init__(
        self,
        memory: Memory | None = None,
        interrupt_handlers: dict[int, Callable[["CPU8086"], None]] | None = None,
    ):
        self.memory = memory or Memory()
        self.regs = {name: 0 for name in REG16}
        self.segs = {name: 0 for name in SEGMENTS}
        self.ip = 0
        self.flags = 0x0002
        self.halted = False
        self.instructions = 0
        self.interrupt_handlers = interrupt_handlers or {}
        self.segment_override: str | None = None

    def reset(self) -> None:
        """Reset the 8086 core without clearing the attached physical memory.

        The original 8086/8088 reset state is CS:IP = FFFF:0000, which
        addresses physical 0xFFFF0. Firmware must already be mapped there.
        """
        for name in REG16:
            self.regs[name] = 0
        for name in SEGMENTS:
            self.segs[name] = 0
        self.segs["CS"] = 0xFFFF
        self.ip = 0
        self.flags = 0x0002
        self.halted = False
        self.instructions = 0
        self.segment_override = None

    def load_program(self, code: bytes, segment: int = 0, offset: int = 0x7C00) -> None:
        self.memory.load(Memory.physical(segment, offset), code)
        self.segs["CS"] = segment & MASK16
        self.ip = offset & MASK16
        self.halted = False
        self.instructions = 0

    def _fetch8(self) -> int:
        value = self.memory.read8(self.segs["CS"], self.ip)
        self.ip = (self.ip + 1) & MASK16
        return value

    def _fetch16(self) -> int:
        lo = self._fetch8()
        return lo | (self._fetch8() << 8)

    def _get_reg8(self, index: int) -> int:
        name, shift = BYTE_REGS[index & 7]
        return (self.regs[name] >> shift) & 0xFF

    def _set_reg8(self, index: int, value: int) -> None:
        name, shift = BYTE_REGS[index & 7]
        mask = 0xFF << shift
        self.regs[name] = (self.regs[name] & ~mask) | ((value & 0xFF) << shift)

    def _set_szp(self, value: int, bits: int) -> None:
        mask = (1 << bits) - 1
        value &= mask
        self.flags &= ~(SF | ZF | PF)
        if value == 0:
            self.flags |= ZF
        if value & (1 << (bits - 1)):
            self.flags |= SF
        if (value & 0xFF).bit_count() % 2 == 0:
            self.flags |= PF

    def _add(self, left: int, right: int, bits: int) -> int:
        mask = (1 << bits) - 1
        sign = 1 << (bits - 1)
        full = (left & mask) + (right & mask)
        result = full & mask
        self.flags &= ~(CF | OF | AF)
        if full > mask:
            self.flags |= CF
        if (~(left ^ right) & (left ^ result) & sign) != 0:
            self.flags |= OF
        if (left ^ right ^ result) & 0x10:
            self.flags |= AF
        self._set_szp(result, bits)
        return result

    def _sub(self, left: int, right: int, bits: int) -> int:
        mask = (1 << bits) - 1
        sign = 1 << (bits - 1)
        left &= mask
        right &= mask
        result = (left - right) & mask
        self.flags &= ~(CF | OF | AF)
        if left < right:
            self.flags |= CF
        if ((left ^ right) & (left ^ result) & sign) != 0:
            self.flags |= OF
        if (left ^ right ^ result) & 0x10:
            self.flags |= AF
        self._set_szp(result, bits)
        return result

    def _adc(self, left: int, right: int, bits: int) -> int:
        mask = (1 << bits) - 1
        sign = 1 << (bits - 1)
        left &= mask
        right &= mask
        carry = 1 if self.flags & CF else 0
        full = left + right + carry
        result = full & mask
        self.flags &= ~(CF | OF | AF)
        if full > mask:
            self.flags |= CF
        if (~(left ^ right) & (left ^ result) & sign) != 0:
            self.flags |= OF
        if (left ^ right ^ result) & 0x10:
            self.flags |= AF
        self._set_szp(result, bits)
        return result

    def _sbb(self, left: int, right: int, bits: int) -> int:
        mask = (1 << bits) - 1
        sign = 1 << (bits - 1)
        left &= mask
        right &= mask
        borrow = 1 if self.flags & CF else 0
        result = (left - right - borrow) & mask
        self.flags &= ~(CF | OF | AF)
        if left < right + borrow:
            self.flags |= CF
        if ((left ^ right) & (left ^ result) & sign) != 0:
            self.flags |= OF
        if (left ^ right ^ result) & 0x10:
            self.flags |= AF
        self._set_szp(result, bits)
        return result

    def _logic(self, value: int, bits: int) -> int:
        self.flags &= ~(CF | OF | AF)
        self._set_szp(value, bits)
        return value & ((1 << bits) - 1)

    def _modrm_registers(self) -> tuple[int, int]:
        modrm = self._fetch8()
        if (modrm >> 6) != 0b11:
            raise WhyError("Why Edition's first CPU milestone supports register-only ModRM operands")
        return (modrm >> 3) & 7, modrm & 7

    def _decode_modrm(self) -> tuple[int, int, int]:
        modrm = self._fetch8()
        return (modrm >> 6) & 3, (modrm >> 3) & 7, modrm & 7

    def _effective_address(self, mod: int, rm: int) -> tuple[int, int]:
        """Decode the original 8086 16-bit addressing matrix."""
        if mod == 3:
            raise ValueError("register ModRM does not have an effective address")
        base_pairs = (
            ("BX", "SI"), ("BX", "DI"), ("BP", "SI"), ("BP", "DI"),
            ("SI", None), ("DI", None), ("BP", None), ("BX", None),
        )
        if mod == 0 and rm == 6:
            offset = self._fetch16()
            return self.segs[self.segment_override or "DS"], offset
        first, second = base_pairs[rm]
        offset = self.regs[first]
        if second:
            offset += self.regs[second]
        if mod == 1:
            displacement = self._fetch8()
            if displacement & 0x80:
                displacement -= 0x100
            offset += displacement
        elif mod == 2:
            displacement = self._fetch16()
            if displacement & 0x8000:
                displacement -= 0x10000
            offset += displacement
        segment = "SS" if first == "BP" else "DS"
        return self.segs[self.segment_override or segment], offset & MASK16

    def _read_rm(self, mod: int, rm: int, bits: int) -> int:
        if mod == 3:
            return self.regs[REG16[rm]] if bits == 16 else self._get_reg8(rm)
        segment, offset = self._effective_address(mod, rm)
        return (self.memory.read16(segment, offset) if bits == 16
                else self.memory.read8(segment, offset))

    def _write_rm(self, mod: int, rm: int, bits: int, value: int) -> None:
        if mod == 3:
            if bits == 16:
                self.regs[REG16[rm]] = value & MASK16
            else:
                self._set_reg8(rm, value)
            return
        segment, offset = self._effective_address(mod, rm)
        if bits == 16:
            self.memory.write16(segment, offset, value)
        else:
            self.memory.write8(segment, offset, value)

    def _read_reg(self, index: int, bits: int) -> int:
        return self.regs[REG16[index]] if bits == 16 else self._get_reg8(index)

    def _write_reg(self, index: int, bits: int, value: int) -> None:
        if bits == 16:
            self.regs[REG16[index]] = value & MASK16
        else:
            self._set_reg8(index, value)

    def _push(self, value: int) -> None:
        self.regs["SP"] = (self.regs["SP"] - 2) & MASK16
        self.memory.write16(self.segs["SS"], self.regs["SP"], value)

    def _pop(self) -> int:
        value = self.memory.read16(self.segs["SS"], self.regs["SP"])
        self.regs["SP"] = (self.regs["SP"] + 2) & MASK16
        return value

    def step(self) -> None:
        if self.halted:
            return
        start_ip = self.ip
        self.segment_override = None
        repeat_prefix: int | None = None
        opcode = self._fetch8()
        prefix_count = 0
        segment_prefixes = {0x26: "ES", 0x2E: "CS", 0x36: "SS", 0x3E: "DS"}
        while opcode in segment_prefixes or opcode in (0xF2, 0xF3):
            prefix_count += 1
            if prefix_count >= 15:
                self.ip = start_ip
                raise WhyError("instruction exceeds the 8086 15-byte maximum")
            if opcode in segment_prefixes:
                self.segment_override = segment_prefixes[opcode]
            else:
                repeat_prefix = opcode
            opcode = self._fetch8()
        self.instructions += 1

        if opcode in (0xA4, 0xA5, 0xAA, 0xAB, 0xAC, 0xAD, 0xA6, 0xA7, 0xAE, 0xAF):
            # MOVS/STOS/LODS/CMPS/SCAS. Source uses override-or-DS;
            # string destinations and scan/compare operands always use ES.
            bits = 8 if opcode in (0xA4, 0xAA, 0xAC, 0xA6, 0xAE) else 16
            width = bits // 8
            source_segment = self.segs[self.segment_override or "DS"]
            repeated = repeat_prefix is not None
            remaining = self.regs["CX"] if repeated else 1
            while remaining:
                si = self.regs["SI"]
                di = self.regs["DI"]
                if opcode in (0xA4, 0xA5):  # MOVS
                    value = (self.memory.read8(source_segment, si) if bits == 8
                             else self.memory.read16(source_segment, si))
                    if bits == 8:
                        self.memory.write8(self.segs["ES"], di, value)
                    else:
                        self.memory.write16(self.segs["ES"], di, value)
                elif opcode in (0xAA, 0xAB):  # STOS
                    value = self._get_reg8(0) if bits == 8 else self.regs["AX"]
                    if bits == 8:
                        self.memory.write8(self.segs["ES"], di, value)
                    else:
                        self.memory.write16(self.segs["ES"], di, value)
                elif opcode in (0xAC, 0xAD):  # LODS
                    value = (self.memory.read8(source_segment, si) if bits == 8
                             else self.memory.read16(source_segment, si))
                    if bits == 8:
                        self._set_reg8(0, value)
                    else:
                        self.regs["AX"] = value
                elif opcode in (0xA6, 0xA7):  # CMPS: source - destination
                    left = (self.memory.read8(source_segment, si) if bits == 8
                            else self.memory.read16(source_segment, si))
                    right = (self.memory.read8(self.segs["ES"], di) if bits == 8
                             else self.memory.read16(self.segs["ES"], di))
                    self._sub(left, right, bits)
                else:  # SCAS: accumulator - ES:DI
                    right = (self.memory.read8(self.segs["ES"], di) if bits == 8
                             else self.memory.read16(self.segs["ES"], di))
                    left = self._get_reg8(0) if bits == 8 else self.regs["AX"]
                    self._sub(left, right, bits)

                delta = -width if self.flags & DF else width
                if opcode in (0xA4, 0xA5, 0xAC, 0xAD, 0xA6, 0xA7):
                    self.regs["SI"] = (self.regs["SI"] + delta) & MASK16
                if opcode in (0xA4, 0xA5, 0xAA, 0xAB, 0xA6, 0xA7, 0xAE, 0xAF):
                    self.regs["DI"] = (self.regs["DI"] + delta) & MASK16

                if repeated:
                    self.regs["CX"] = (self.regs["CX"] - 1) & MASK16
                    remaining -= 1
                    if opcode in (0xA6, 0xA7, 0xAE, 0xAF):
                        if repeat_prefix == 0xF3 and not (self.flags & ZF):
                            break
                        if repeat_prefix == 0xF2 and (self.flags & ZF):
                            break
            return

        if opcode == 0x90:  # NOP
            return
        if opcode == 0xF4:  # HLT
            self.halted = True
            return
        if 0xB8 <= opcode <= 0xBF:  # MOV r16, imm16
            self.regs[REG16[opcode - 0xB8]] = self._fetch16()
            return
        if 0xB0 <= opcode <= 0xB7:  # MOV r8, imm8
            self._set_reg8(opcode - 0xB0, self._fetch8())
            return
        if 0x40 <= opcode <= 0x47:  # INC r16 (CF unchanged)
            name = REG16[opcode - 0x40]
            old_cf = self.flags & CF
            self.regs[name] = self._add(self.regs[name], 1, 16)
            self.flags = (self.flags & ~CF) | old_cf
            return
        if 0x48 <= opcode <= 0x4F:  # DEC r16 (CF unchanged)
            name = REG16[opcode - 0x48]
            old_cf = self.flags & CF
            self.regs[name] = self._sub(self.regs[name], 1, 16)
            self.flags = (self.flags & ~CF) | old_cf
            return
        if 0x50 <= opcode <= 0x57:  # PUSH r16
            self._push(self.regs[REG16[opcode - 0x50]])
            return
        if 0x58 <= opcode <= 0x5F:  # POP r16
            self.regs[REG16[opcode - 0x58]] = self._pop()
            return
        if opcode in (0x80, 0x81, 0x83):  # Group 1 immediate arithmetic
            mod, extension, rm = self._decode_modrm()
            bits = 8 if opcode == 0x80 else 16
            # 8086 encoding order is ModRM, displacement, then immediate.
            ea = self._effective_address(mod, rm) if mod != 3 else None
            immediate = self._fetch8() if opcode in (0x80, 0x83) else self._fetch16()
            if opcode == 0x83 and immediate & 0x80:
                immediate -= 0x100
            mask = (1 << bits) - 1
            if ea is None:
                left = self._read_rm(mod, rm, bits)
            else:
                seg, off = ea
                left = self.memory.read16(seg, off) if bits == 16 else self.memory.read8(seg, off)
            right = immediate & mask
            if extension == 0:  # ADD
                result = self._add(left, right, bits)
            elif extension == 1:  # OR
                result = self._logic(left | right, bits)
            elif extension == 2:  # ADC
                result = self._adc(left, right, bits)
            elif extension == 3:  # SBB
                result = self._sbb(left, right, bits)
            elif extension == 4:  # AND
                result = self._logic(left & right, bits)
            elif extension == 5:  # SUB
                result = self._sub(left, right, bits)
            elif extension == 6:  # XOR
                result = self._logic(left ^ right, bits)
            else:  # CMP, no destination write
                self._sub(left, right, bits)
                return
            if ea is None:
                self._write_rm(mod, rm, bits, result)
            elif bits == 16:
                self.memory.write16(ea[0], ea[1], result)
            else:
                self.memory.write8(ea[0], ea[1], result)
            return
        if opcode in (0x04, 0x05, 0x0C, 0x0D, 0x14, 0x15,
                      0x1C, 0x1D, 0x24, 0x25, 0x2C, 0x2D,
                      0x34, 0x35, 0x3C, 0x3D):
            # Accumulator-immediate ALU family: AL for even-width byte forms,
            # AX for odd-width word forms. The opcode selects the Group-1 op.
            bits = 8 if (opcode & 1) == 0 else 16
            immediate = self._fetch8() if bits == 8 else self._fetch16()
            left = self._get_reg8(0) if bits == 8 else self.regs["AX"]
            operation = (opcode >> 3) & 7
            if operation == 0:
                result = self._add(left, immediate, bits)
            elif operation == 1:
                result = self._logic(left | immediate, bits)
            elif operation == 2:
                result = self._adc(left, immediate, bits)
            elif operation == 3:
                result = self._sbb(left, immediate, bits)
            elif operation == 4:
                result = self._logic(left & immediate, bits)
            elif operation == 5:
                result = self._sub(left, immediate, bits)
            elif operation == 6:
                result = self._logic(left ^ immediate, bits)
            else:
                self._sub(left, immediate, bits)
                return
            if bits == 8:
                self._set_reg8(0, result)
            else:
                self.regs["AX"] = result
            return
        if opcode in (0x88, 0x89, 0x8A, 0x8B):  # MOV r/m,r and r,r/m
            mod, reg, rm = self._decode_modrm()
            bits = 8 if opcode in (0x88, 0x8A) else 16
            if opcode in (0x88, 0x89):
                self._write_rm(mod, rm, bits, self._read_reg(reg, bits))
            else:
                self._write_reg(reg, bits, self._read_rm(mod, rm, bits))
            return
        if opcode in (
            0x00, 0x01, 0x02, 0x03, 0x28, 0x29, 0x2A, 0x2B,
            0x30, 0x31, 0x32, 0x33, 0x38, 0x39, 0x3A, 0x3B,
        ):
            mod, reg, rm = self._decode_modrm()
            bits = 8 if (opcode & 1) == 0 else 16
            direction = bool(opcode & 2)
            operation = opcode & 0xF8
            # Resolve a memory effective address exactly once. Displacement
            # bytes belong to the instruction stream; decoding them again
            # during the write would advance IP into the next instruction.
            ea = self._effective_address(mod, rm) if mod != 3 else None
            if direction:
                left = self._read_reg(reg, bits)
                if ea is None:
                    right = self._read_rm(mod, rm, bits)
                else:
                    right = (self.memory.read16(*ea) if bits == 16
                             else self.memory.read8(*ea))
            else:
                if ea is None:
                    left = self._read_rm(mod, rm, bits)
                else:
                    left = (self.memory.read16(*ea) if bits == 16
                             else self.memory.read8(*ea))
                right = self._read_reg(reg, bits)
            if operation == 0x00:
                result = self._add(left, right, bits)
            elif operation == 0x28:
                result = self._sub(left, right, bits)
            elif operation == 0x30:
                result = self._logic(left ^ right, bits)
            else:  # CMP: flags only
                self._sub(left, right, bits)
                return
            if direction:
                self._write_reg(reg, bits, result)
            elif ea is None:
                self._write_rm(mod, rm, bits, result)
            elif bits == 16:
                self.memory.write16(ea[0], ea[1], result)
            else:
                self.memory.write8(ea[0], ea[1], result)
            return
        if opcode == 0xEB:  # JMP short
            displacement = self._fetch8()
            if displacement & 0x80:
                displacement -= 0x100
            self.ip = (self.ip + displacement) & MASK16
            return
        if opcode in (0x74, 0x75):  # JZ/JNZ short
            displacement = self._fetch8()
            if displacement & 0x80:
                displacement -= 0x100
            take = bool(self.flags & ZF)
            if take == (opcode == 0x74):
                self.ip = (self.ip + displacement) & MASK16
            return
        if opcode in (0xE9, 0xE8):  # JMP/CALL near
            displacement = self._fetch16()
            if displacement & 0x8000:
                displacement -= 0x10000
            if opcode == 0xE8:
                self._push(self.ip)
            self.ip = (self.ip + displacement) & MASK16
            return
        if opcode == 0xC3:  # RET near
            self.ip = self._pop()
            return
        if opcode == 0xFA:
            self.flags &= ~IF  # CLI
            return
        if opcode == 0xFB:
            self.flags |= IF  # STI
            return
        if opcode == 0xFC:
            self.flags &= ~DF  # CLD
            return
        if opcode == 0xFD:
            self.flags |= DF  # STD
            return
        if opcode == 0xCD:  # INT imm8: host-provided hook, no fake BIOS
            vector = self._fetch8()
            handler = self.interrupt_handlers.get(vector)
            if handler is None:
                self.ip = start_ip
                self.instructions -= 1
                raise WhyError(f"interrupt {vector:#04x} has no registered firmware handler")
            handler(self)
            return
        self.ip = start_ip
        self.instructions -= 1
        raise UnsupportedOpcode(opcode, self.segs["CS"], start_ip)

    def run(self, max_instructions: int = 100_000) -> int:
        if max_instructions < 1:
            raise ValueError("max_instructions must be positive")
        executed = 0
        while not self.halted and executed < max_instructions:
            self.step()
            executed += 1
        return executed
