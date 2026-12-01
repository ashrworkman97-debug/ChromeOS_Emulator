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
        return ((segment & MASK16) << 4 | (offset & MASK16)) & MASK20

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

    Implemented instructions: NOP, HLT, MOV immediate/register, register-only
    MOV/ADD/SUB/XOR/CMP, ADD/SUB/CMP AX-immediate, INC/DEC, PUSH/POP,
    near CALL/RET, short/near JMP, JZ/JNZ, CLI/STI, CLD/STD, and INT hooks.
    Memory ModRM addressing, interrupts/BIOS, I/O ports, and peripherals are
    intentionally not implemented yet.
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

    def _logic(self, value: int, bits: int) -> int:
        self.flags &= ~(CF | OF | AF)
        self._set_szp(value, bits)
        return value & ((1 << bits) - 1)

    def _modrm_registers(self) -> tuple[int, int]:
        modrm = self._fetch8()
        if (modrm >> 6) != 0b11:
            raise WhyError("Why Edition's first CPU milestone supports register-only ModRM operands")
        return (modrm >> 3) & 7, modrm & 7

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
        opcode = self._fetch8()
        self.instructions += 1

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
        if opcode in (0x05, 0x2D, 0x3D):  # ADD/SUB/CMP AX, imm16
            immediate = self._fetch16()
            if opcode == 0x05:
                self.regs["AX"] = self._add(self.regs["AX"], immediate, 16)
            else:
                result = self._sub(self.regs["AX"], immediate, 16)
                if opcode == 0x2D:
                    self.regs["AX"] = result
            return
        if opcode in (0x89, 0x8B):  # MOV r/m16,r16 or r16,r/m16 (register form)
            reg, rm = self._modrm_registers()
            if opcode == 0x89:
                self.regs[REG16[rm]] = self.regs[REG16[reg]]
            else:
                self.regs[REG16[reg]] = self.regs[REG16[rm]]
            return
        if opcode in (0x01, 0x03, 0x29, 0x2B, 0x31, 0x33, 0x39, 0x3B):
            reg, rm = self._modrm_registers()
            dest_index, src_index = (rm, reg) if opcode in (0x01, 0x29, 0x31, 0x39) else (reg, rm)
            left = self.regs[REG16[dest_index]]
            right = self.regs[REG16[src_index]]
            if opcode in (0x01, 0x03):
                self.regs[REG16[dest_index]] = self._add(left, right, 16)
            elif opcode in (0x29, 0x2B):
                self.regs[REG16[dest_index]] = self._sub(left, right, 16)
            elif opcode in (0x31, 0x33):
                self.regs[REG16[dest_index]] = self._logic(left ^ right, 16)
            else:
                self._sub(left, right, 16)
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
