# Why Edition

Why Edition is an experimental, from-scratch PC emulation engine inside ChromeOS VM Studio. It is isolated from the established Bochs backend and does not call Bochs, QEMU, crosvm, VirtualBox, Unicorn, DOSBox, or another emulator as its execution engine.

## Current CPU milestone

The 8086 interpreter has a tested subset of real-mode instructions, 1 MiB wrapped memory, register/segment state, ModRM addressing, ALU/flags, stack/control flow, segment overrides, and byte/word string operations with REP variants. `WhyMachine` now composes that CPU with a 20-bit MemoryBus, 640 KiB conventional RAM, and a 64 KiB read-only firmware window at F0000–FFFFF. It is still an incomplete PC.

This is **not bootable**: the composed machine can execute synthetic instructions from the mapped reset-vector ROM at physical 0xFFFF0, but there is no real BIOS, firmware services, I/O device path, PIC/PIT, VGA, keyboard controller, IDE controller, or guest boot path. Unsupported instructions fail loudly with CS:IP.

## Architecture-first roadmap

The CPU is not the machine skeleton. The next work is explicitly design and integration, not another isolated instruction batch.

1. **PC architecture contract (design in progress):** see [WHY_PC_ARCHITECTURE.md](WHY_PC_ARCHITECTURE.md). Define component ownership, Machine composition/reset, physical memory map, immutable ROM mapping, MemoryBus and IoBus contracts, interrupt/timing boundaries, boot-device flow, and measurable milestone gates.
2. **Bus seams (primitives started):** `why_pc.py` now supplies physical MemoryBus/IoBus decoders, RAM/ROM regions, overlap checks, open-bus I/O reads, and trace hooks with focused tests. CPU8086 now accepts a SegmentedMemoryAdapter over MemoryBus; focused integration tests exercise instruction fetch through mapped RAM. Full regression validation remains required before calling this gate complete.
3. **CPU reset and minimal composition implemented:** `WhyMachine` maps conventional RAM and the read-only firmware window, connects `CPU8086` through `SegmentedMemoryAdapter`, and resets to CS:IP FFFF:0000. Tests execute a synthetic ROM at 0xFFFF0 and verify RAM/ROM persist across CPU reset. Next: firmware services, device reset coordination, and boot-media interface.
4. **Minimal firmware path:** execute firmware from the reset vector; provide only explicit services needed for the first test boot.
5. **Boot-device path:** firmware reads a known 512-byte sector through the device interface, checks 55 AA, loads 0000:7C00, and transfers execution. Require a repeatable end-to-end test proving real guest code ran.
6. **Only then add target devices:** interrupt controller, timer, keyboard, VGA, and IDE/ATA in the order required by a declared boot target. Do not implement a pretend full PC by adding disconnected device classes.
7. **Broaden guest compatibility** incrementally from tiny DOS-compatible test media; record actual test results and unsupported behavior.
8. **Why Edition GUI backend** only after it boots real guest code reliably. The native manager and Bochs backend remain intact and usable.

### Architecture acceptance rule

No additional instruction-family expansion is the next milestone until the bus seams and reset contract are implemented and tested. Each stage must have tests, a bounded scope, and a commit. Do not label Why Edition bootable until the end-to-end boot-sector test passes; do not claim OS compatibility from a CPU unit test.

## Performance and host

Why Edition is interpreted software emulation and will be CPU-limited on a low-power Chromebook. Windows 10/11 compatibility or performance is not promised.

The app runs as a native Linux desktop application inside ChromeOS's Linux development environment (Crostini); ChromeOS is the host, other x86 OSes are guests. Crostini is required. The app cannot bypass ChromeOS restrictions or call privileged Concierge/vmc APIs.
