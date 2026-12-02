# Why Edition

Why Edition is an experimental, from-scratch PC emulation engine being developed
inside ChromeOS VM Studio. It is intentionally isolated from the existing Bochs
backend and does not call Bochs, QEMU, crosvm, VirtualBox, Unicorn, DOSBox, or
another emulator as an execution engine.

## First milestone: 8086 interpreter

The initial core provides:
- 1 MiB of byte-addressable memory and 20-bit real-mode address wrapping
- 16-bit general and segment registers
- segmented physical-address calculation
- 16-bit ModRM effective-address decoding (all original 8086 base/index combinations)
- DS/SS default segment selection and direct, disp8, and disp16 addressing
- byte/word MOV and register-memory ADD, SUB, XOR, CMP forms
- arithmetic flags, stack operations, near calls/returns, and short branches
- an explicit interrupt-handler hook; no pretend BIOS implementation
- deterministic instruction stepping and an instruction-count limit

This is **not yet a bootable PC**. There is no BIOS, DMA, PIC, PIT, VGA, keyboard,
disk controller, port I/O, protected mode, 32-bit instruction set, or OS loader.
Unsupported instructions fail loudly with their CS:IP instead of silently
producing incorrect guest state.

## Roadmap

1. Initial 8086 interpreter and unit tests (implemented; branch CI result not yet visible).
2. Finish arithmetic-immediate/group opcodes, segment overrides, and prefix handling.
3. Complete string instructions and validate flags against instruction-level test vectors.
3. Memory bus and x86 I/O-port abstraction.
4. BIOS firmware layer and reset/boot-vector behavior.
5. PIC/PIT, keyboard controller, VGA text mode, and IDE/ATA device models.
6. Read a user-supplied boot sector and execute it on the custom CPU.
7. Boot tiny DOS-compatible test media, then broaden compatibility incrementally.
8. Add a native GUI backend selector for Why Edition only after its machine can
   boot real guest code. Keep Bochs available as the separate established backend.

The long-term goal is real x86 PC software emulation. Windows 10 compatibility is
not promised and is far beyond the initial milestones. Performance will be limited
by an interpreted CPU core on a low-power Chromebook.

## Build and test

The core uses only Python's standard library. From the repository root:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_why_engine.py' -v
```

Why Edition is designed to run as a native Linux application inside ChromeOS's
Linux development environment (Crostini). It cannot bypass ChromeOS host
restrictions or access privileged Concierge/vmc APIs.
