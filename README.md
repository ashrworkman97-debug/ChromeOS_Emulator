# ChromeOS VM Studio

**A native graphical x86 PC emulator manager for Chromebooks.** The application runs inside ChromeOS's Linux development environment (**Crostini**) and appears in the ChromeOS Launcher through Linux app integration. ChromeOS is the host; guests are other operating systems such as DOS, older Windows, and compatible Linux/BSD x86 systems. This application does not emulate ChromeOS.

The primary backend is **Bochs**, a full-PC software emulator. The manager launches each guest in Bochs's own graphical window; it does not draw a pretend guest display inside the manager. There is no browser/PWA/extension/Android front end, no QEMU dependency or fallback, and no privileged Concierge/vmc access.

## Install on ChromeOS

1. Enable **Settings → Developers → Linux development environment** on the Chromebook.
2. Open the Linux Terminal and clone the repository inside Crostini:

```sh
git clone https://github.com/ashrworkman97-debug/ChromeOS_Emulator.git
cd ChromeOS_Emulator
chmod +x scripts/install-crostini.sh
./scripts/install-crostini.sh
```

The installer uses Debian packages for Bochs, the SDL display plugin, system/VGA BIOS packages, Tkinter, and Python packaging tools. It creates the application environment under `~/.local/opt/chromeos-vm-studio` and registers a Linux desktop launcher. Launch **ChromeOS VM Studio** from the ChromeOS Launcher under **Linux apps**.

For a manual development launch after installing dependencies:

```sh
PYTHONPATH=src python3 -m chromeos_vm.gui
```

## Create and run a guest

Use **New VM** to choose a profile name, conservative RAM allocation, sparse disk size, CPU model, PCI chipset, and optional installation ISO. Select the VM and choose **Boot**. Bochs opens its actual emulated PC display in a separate window. Install the guest OS onto the virtual disk using its normal installer.

The manager also supports editing stopped-VM settings, IDE primary/secondary disk management, CD-ROM placement, floppy A/B media, BIOS boot order, optional SB16/PC-speaker audio, custom bochsrc editing with static validation, diagnostics, logs, ZIP backup/restore, and independent VM cloning. Deleting a VM requires explicit confirmation. Detaching a secondary disk preserves its data.

CLI examples:

```sh
chromeos-vm check
chromeos-vm create dos-test --memory-mib 128 --disk-gib 2 --iso /path/to/installer.iso
chromeos-vm start dos-test
chromeos-vm info dos-test
chromeos-vm diagnose dos-test
chromeos-vm stop dos-test
chromeos-vm list
chromeos-vm export dos-test /path/to/dos-test.cvms.zip
chromeos-vm clone dos-test dos-test-copy
chromeos-vm delete dos-test
```

VM profiles and disks are stored under `~/.local/share/chromeos-vm-studio` by default. Set `CHROMEOS_VM_HOME` to select another location. Application updates do not replace this VM-data directory.

## Performance and compatibility

Bochs models an x86 PC (CPU, BIOS, VGA, IDE, CD-ROM, keyboard, mouse, and optional devices supported by the installed build). It runs in software and does not require `/dev/kvm` or nested virtualization. That makes it suitable for Crostini environments where hardware virtualization is unavailable, but instruction emulation is substantially slower than hardware-accelerated virtualization.

Start with modest RAM and older or lightweight guests, especially on low-power Chromebook hardware such as Intel N-series systems. Modern/high-end guests can be extremely slow; Windows 10/11 performance is not promised. Guest CPU models and device availability depend on the installed Bochs build.

Crostini itself runs within ChromeOS's virtualization/container stack. An ordinary Linux app cannot bypass ChromeOS host restrictions or manage ChromeOS system VMs through private Concierge APIs. A possible future crosvm/KVM backend would be optional only, gated on actual `/dev/kvm` and nested-virtualization availability, and limited to compatible same-architecture/virtio guests. It is not part of the required Bochs path. VirtualBox-style custom kernel modules are not assumed.

Use guest installation media and any additional firmware you are legally entitled to use. The project does not bundle proprietary operating-system images or proprietary ROM dumps. Debian's Bochs/BIOS packages supply the supported system and VGA BIOS files; the installer and diagnostics check their availability.

## Save states

The manager prepares private folders for Bochs's documented Suspend workflow and can launch Bochs with its documented `-r` restore option. Save states are distinct from ZIP backups and can rewind the managed disk images when restored. Export a separate ZIP backup before restoring if later disk changes must be retained. Although the UI and mocked lifecycle tests cover the workflow, automated CI does **not** yet prove a real Bochs suspend/restore round trip.

## Automatic application updates

The application checks the repository's `main` branch in the background, with a 12-hour cooldown. When an update is available, it downloads a bounded source archive, validates and safely extracts it, reinstalls the application into the existing private virtual environment, records the installed commit after successful installation, and prompts for a restart. The updater changes application files only; VM profiles and disks remain separate.

Use the **Updates** button or force an immediate check:

```sh
chromeos-vm update --force
```

Older installations that predate the built-in updater need a one-time source refresh and installer run:

```sh
cd ~/ChromeOS_Emulator
git pull --ff-only
./scripts/install-crostini.sh
```

After that refresh, automatic updates are handled by the application. A network connection is required.

## Development and tests

```sh
python3 -m unittest discover -s tests -v
```

CI runs Python 3.11, 3.12, and 3.13 tests, a native Tk GUI smoke test, and real Debian Bochs parser/device-initialization checks. These tests validate configuration and management behavior; they are not a full guest OS installation matrix. The project owner has separately reported successful guest OS boots on a physical Chromebook through Crostini, but compatibility varies by guest, Bochs build, and Chromebook.

See [ARCHITECTURE.md](ARCHITECTURE.md) and [COMPATIBILITY.md](COMPATIBILITY.md) for implementation and support details.
