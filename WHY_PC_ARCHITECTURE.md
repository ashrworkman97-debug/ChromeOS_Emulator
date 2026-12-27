# Why Edition: Minimal PC Skeleton (Architecture Contract)

**Status: bus primitives, segmented CPU memory adapter, 8086 reset-vector behavior, and minimal machine composition implemented; firmware services and boot-device path pending.** This contract defines the machine that Why Edition's custom CPU will inhabit. It precedes BIOS implementation, device code, and further instruction expansion. A component is not integrated merely because its class or instructions exist.

Why Edition is an independent, from-scratch software emulator. Bochs is ChromeOS VM Studio's separate established backend; it is not a component or fallback execution engine for Why Edition.

## Machine boundary
The first target is a deterministic, single-CPU, 16-bit real-mode original-PC-compatible machine. It is not yet an AT, protected-mode PC, or general-purpose OS platform. The first integration milestone boots one known 512-byte test boot sector through the same reset and device path intended for real media.

The machine owns CPU lifecycle; physical-memory decoding and firmware visibility; a separate 16-bit I/O-port space; explicit device slots; interrupt wiring; boot media; and bounded execution/diagnostics. Missing hardware must not be silently fabricated. Unsupported accesses remain observable errors or follow a named open-bus policy.

## Ownership and wiring

```
Machine (composition root / reset / run budget)
 ├─ CPU8086 ── instruction/data ── MemoryBus
 │                              ├─ RAM (IVT + BDA + conventional RAM)
 │                              ├─ video aperture (explicit stub initially)
 │                              ├─ option-ROM region (reserved)
 │                              └─ immutable system BIOS ROM (reset vector)
 ├─ CPU IN/OUT ── IoBus ── registered port devices
 ├─ interrupt boundary ── InterruptController (later PIC)
 ├─ deterministic cycle budget ── device tick (later PIT)
 ├─ BootDevice ── sector read ── guest RAM at 0x7C00
 └─ Firmware ── reset entry and explicit BIOS services (later)
```

CPU depends on narrow bus interfaces, not concrete bytearray storage or BIOS/device classes. Machine composes and connects components. Devices may not reach into CPU registers except through a documented interrupt interface. No wall-clock or background thread timing in deterministic test mode.

## Initial physical memory map
The initial 20-bit, 1 MiB PC map is a decoder, not a claim that every byte is usable RAM.

| Physical range | Initial ownership |
|---|---|
| 00000–003FF | RAM: 256-entry interrupt vector table |
| 00400–004FF | RAM: BIOS Data Area reservation |
| 00500–9FFFF | Conventional RAM, bounded by configured RAM |
| A0000–BFFFF | Video aperture; explicit unmapped/stub until implemented |
| C0000–EFFFF | Reserved option-ROM/adapter space; unmapped until claimed |
| F0000–FFFFF | 64 KiB system BIOS ROM, read-only |

Configured RAM must be range-checked below 0xA0000. Holes/reserved accesses follow named policy. Writes to ROM never alter firmware bytes. Segment:offset translation belongs to the CPU; physical-region decoding belongs to MemoryBus.

For the original 8086/8088 core, the reset state is **CS:IP = FFFF:0000**, addressing physical **0xFFFF0**. (Later x86 generations use a different visible CS:IP reset state.) CPU must not start at 0000:7C00. Firmware executes from mapped ROM and selects the boot device.

## Bus contracts

### MemoryBus
- `read8(address)`, `write8(address, value)`; little-endian word helpers with defined boundary behavior.
- Centralized decode. Regions register explicit ranges; overlaps rejected unless deliberate priority is specified.
- Optional access trace for tests and debugging.
- CPU logical address calculation remains separate from device/region decode.

### IoBus
- Independent 0x0000–0xFFFF port space.
- `read8(port)`, `write8(port, value)` and defined word operations; port masking consistent.
- Device ranges/ports explicitly registered. Unclaimed-port behavior documented and traceable.
- Implement IN/OUT only after this interface is tested; I/O is never simulated by arbitrary RAM writes.

### Lifecycle and timing
Each device has defined `reset()` and, where needed, deterministic `tick(cycles)`. Machine controls registration and teardown. Interrupts are delivered at a defined CPU instruction boundary, not through ad hoc BIOS callbacks.

## Gate B implementation status

`src/chromeos_vm/why_pc.py` now provides a 20-bit physical `MemoryBus`, non-overlapping region registration, writable `RAM`, immutable `ROM`, 16-bit `IoBus`, explicit unclaimed-port `0xFF` behavior, and optional access traces. The bus primitives are intentionally independent of `CPU8086`: the interpreter accepts `SegmentedMemoryAdapter`, translating segment:offset accesses into physical MemoryBus accesses. Focused tests execute CPU instructions through mapped RAM and verify unmapped accesses fault. The complete existing CPU regression suite still needs a fresh CI pass before Gate B is declared fully validated.

## CPU integration sequence
Preserve existing instruction tests while refactoring:
1. **Implemented:** inject `SegmentedMemoryAdapter` over a mapped MemoryBus; preserve segmented addressing and test instruction fetch/data access through the bus.
2. **CPU reset implemented:** `CPU8086.reset()` clears registers/flags and enters the original 8086 reset state `FFFF:0000` without clearing mapped memory. A focused test executes instructions fetched from a read-only ROM at physical `0xFFFF0`.
3. **Partially implemented:** `WhyMachine` composes 640 KiB conventional RAM, a 64 KiB immutable firmware window at F0000–FFFFF, the segmented CPU adapter, and CPU reset. Unmapped video/option-ROM holes remain faults. Still pending: device reset coordination, firmware services, and IoBus-connected CPU IN/OUT.
4. Preserve bounded `step()` / `run(max_instructions)` and define interrupt-boundary semantics.

**No more instruction-family expansion is the next milestone** until bus seams and reset contract are implemented and tested.

## Save-state requirement (Why Edition)
Why Edition must eventually implement its own save-state format because it does not use Bochs. This is a later machine-level feature, not a reason to serialize the current CPU-only interpreter prematurely. The regular Bochs backend should continue to rely on Bochs' own documented suspend/restore mechanism; it must not grow a second, app-owned emulator-state implementation.

Once a complete, deterministic machine exists, a Why Edition save state must capture and restore the whole machine consistently: CPU registers/flags and execution position; RAM and immutable-ROM identity; device registers and internal buffers; interrupt-controller and timer state; boot/removable-media identity and position; and any pending device events. The state format must be versioned, validate component compatibility and memory bounds before mutation, reject truncated or mismatched data, and publish saves atomically. Restoring must not silently substitute missing devices or media. Disk-write consistency and whether disk contents are embedded or separately checkpointed must be explicitly designed before claiming a usable snapshot.

Acceptance requires a deterministic save → continue → restore → replay test that proves identical guest-visible behavior, plus corruption/version-mismatch tests. Do not claim Why Edition snapshots until that end-to-end test passes.

## End-to-end boot test (planned)
1. Construct Machine with known firmware image, RAM, and read-only test boot device.
2. Reset components; prove CS:IP fetches mapped ROM at 0xFFFF0.
3. Firmware reads sector 0 through the boot-device interface.
4. Validate bytes 510–511 are 0x55, 0xAA.
5. Copy sector to 0x7C00 through MemoryBus.
6. Transfer control to 0000:7C00 (or documented canonical equivalent).
7. Test boot code emits a marker through a test-visible device/trace and reaches a defined stop condition.

Test fails if CPU is bypassed, firmware is invoked directly instead of executed from reset, test code performs hidden sector loading, or an external emulator is called.

## Gates
- **A — design:** ownership, reset state, map, bus semantics, and boot flow agreed.
- **B — seams:** MemoryBus/IoBus protocols and decoder tests; current CPU tests preserved.
- **C — reset + ROM:** reset-vector fetch from immutable mapped ROM; no loader yet.
- **D — one boot:** firmware + boot-device sector read + transfer into real guest code.
- **E — target peripherals:** add only devices required for a named guest target.
- **F — save states:** after the machine and required devices have explicit serializable state, implement versioned Why-owned save/restore and deterministic replay/corruption tests.

Each gate produces tests and a small commit. Do not call Why Edition bootable before Gate D passes reproducibly. Do not promote it to GUI backend until it boots actual guest code; keep Bochs intact.

## Host boundary
Why Edition is a custom x86 PC software emulator, not a ChromeOS guest. The native application runs inside ChromeOS's Linux development environment (Crostini); it cannot bypass host restrictions or use privileged Concierge/vmc APIs. Bochs remains the practical full-PC backend during this experiment.
