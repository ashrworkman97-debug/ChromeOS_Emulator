# ChromeOS VM Studio

**A native desktop VM/emulator manager for Chromebooks.** It runs as a Linux application inside ChromeOS's Linux development environment (Crostini), and emulates other x86 PC operating systems. It does **not** emulate ChromeOS, run in a browser, or use QEMU.

The native Bochs application is a functional release-candidate implementation under review. It provides a VM library, sparse virtual disks, user-supplied installation media, configuration and diagnostics, boot/stop lifecycle management, IDE/floppy/audio options, ZIP backup/restore, cloning, and Bochs-native save-state integration. Each guest runs in Bochs's own graphical window; the manager does not fake or embed a guest display. The installed app checks GitHub for updates automatically and can install new app versions without replacing VM data.

