import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from chromeos_vm.gui import ChromeOSVMStudio
from chromeos_vm.updater import UpdateResult


class BackgroundUpdaterTests(unittest.TestCase):
    def test_automatic_check_starts_worker_and_returns_result_to_tk_thread(self):
        app = ChromeOSVMStudio.__new__(ChromeOSVMStudio)
        app.root = Mock()
        app.status = Mock()
        app._update_check_active = False
        result = UpdateResult("current", "ChromeOS VM Studio is up to date.", "a" * 40)

        with patch("chromeos_vm.gui.check_for_updates", return_value=result) as check:
            with patch("chromeos_vm.gui.threading.Thread") as thread_factory:
                with patch.object(app, "_finish_update_check") as finish:
                    app.check_updates(manual=False)

                    thread_factory.assert_called_once()
                    thread = thread_factory.return_value
                    thread.start.assert_called_once_with()
                    self.assertTrue(thread_factory.call_args.kwargs["daemon"])
                    self.assertEqual(thread_factory.call_args.kwargs["name"], "vm-studio-updater")

                    # Execute the worker deterministically without creating a
                    # real thread, then run the callback Tk would process.
                    worker = thread_factory.call_args.kwargs["target"]
                    worker()
                    check.assert_called_once_with(force=False)
                    app.root.after.assert_called_once()
                    callback = app.root.after.call_args.args[1]
                    callback()
                    finish.assert_called_once_with(result, False)


class FloppyBMediaUITests(unittest.TestCase):
    def setUp(self):
        self.app = ChromeOSVMStudio.__new__(ChromeOSVMStudio)
        self.app.root = Mock()
        self.app.manager = Mock()
        self.app.status = Mock()
        self.app.selected_name = Mock(return_value="dos-test")
        self.app.refresh = Mock()

    def test_attach_floppy_b_uses_native_file_picker_and_manager(self):
        with patch("chromeos_vm.gui.filedialog.askopenfilename", return_value="/media/data.img"):
            self.app.attach_floppy_b()
        self.app.manager.set_floppy_b.assert_called_once_with("dos-test", "/media/data.img")
        self.app.refresh.assert_called_once()
        self.app.status.set.assert_called_once()
        self.assertIn("secondary floppy drive", self.app.status.set.call_args.args[0])

    def test_eject_floppy_b_clears_profile_media(self):
        self.app.eject_floppy_b()
        self.app.manager.set_floppy_b.assert_called_once_with("dos-test", None)
        self.app.refresh.assert_called_once()


class FloppyMediaUITests(unittest.TestCase):
    def setUp(self):
        self.app = ChromeOSVMStudio.__new__(ChromeOSVMStudio)
        self.app.root = Mock()
        self.app.manager = Mock()
        self.app.status = Mock()
        self.app.selected_name = Mock(return_value="dos-test")
        self.app.refresh = Mock()

    def test_attach_floppy_a_uses_native_file_picker_and_manager(self):
        with patch("chromeos_vm.gui.filedialog.askopenfilename", return_value="/media/boot.img"):
            self.app.attach_floppy_a()
        self.app.manager.set_floppy_a.assert_called_once_with("dos-test", "/media/boot.img")
        self.app.refresh.assert_called_once()
        self.app.status.set.assert_called_once()
        self.assertIn("write-protected", self.app.status.set.call_args.args[0])

    def test_eject_floppy_a_clears_profile_media(self):
        self.app.eject_floppy_a()
        self.app.manager.set_floppy_a.assert_called_once_with("dos-test", None)
        self.app.refresh.assert_called_once()



class IDEStorageUITests(unittest.TestCase):
    def setUp(self):
        self.app = ChromeOSVMStudio.__new__(ChromeOSVMStudio)
        self.app.root = Mock()
        self.app.manager = Mock()
        self.app.status = Mock()
        self.app.selected_name = Mock(return_value="dos-test")
        self.app.refresh = Mock()

    def test_attach_secondary_disk_uses_native_size_prompt_and_manager(self):
        with patch("chromeos_vm.gui.simpledialog.askinteger", return_value=12) as ask:
            self.app.attach_secondary_disk()
        ask.assert_called_once()
        self.app.manager.attach_secondary_disk.assert_called_once_with("dos-test", 12)
        self.app.refresh.assert_called_once()
        self.assertIn("IDE1 master", self.app.status.set.call_args.args[0])

    def test_cancel_secondary_disk_prompt_does_not_change_profile(self):
        with patch("chromeos_vm.gui.simpledialog.askinteger", return_value=None):
            self.app.attach_secondary_disk()
        self.app.manager.attach_secondary_disk.assert_not_called()

    def test_detach_secondary_disk_requires_confirmation_and_preserves_file(self):
        with patch("chromeos_vm.gui.messagebox.askyesno", return_value=True):
            self.app.manager.detach_secondary_disk.return_value = __import__("pathlib").Path("/vm/disk2.raw")
            self.app.detach_secondary_disk()
        self.app.manager.detach_secondary_disk.assert_called_once_with("dos-test")
        self.app.refresh.assert_called_once()
        self.assertIn("data was preserved", self.app.status.set.call_args.args[0])

    def test_cancel_detach_does_not_change_profile(self):
        with patch("chromeos_vm.gui.messagebox.askyesno", return_value=False):
            self.app.detach_secondary_disk()
        self.app.manager.detach_secondary_disk.assert_not_called()

class BackupProgressUITests(unittest.TestCase):
    def _make_app(self):
        app = ChromeOSVMStudio.__new__(ChromeOSVMStudio)
        app.root = Mock()
        app.manager = Mock()
        app.status = Mock()
        app.selected_name = Mock(return_value="dos-test")
        app.refresh = Mock()
        app.table = Mock()
        app.table.exists.return_value = True
        app._set_backup_busy = Mock()
        app._show_task_progress = Mock()
        app._hide_task_progress = Mock()
        app._queue_task_progress = Mock()
        return app

    def test_export_passes_progress_callback_to_background_worker(self):
        from pathlib import Path

        app = self._make_app()
        destination = Path("/tmp/dos-test.zip")
        with patch("chromeos_vm.gui.filedialog.asksaveasfilename",
                   return_value=str(destination)):
            def export_with_progress(manager, name, path, progress=None):
                self.assertIsNotNone(progress)
                progress("Creating backup", 50, 100)
                return destination
            with patch("chromeos_vm.gui.export_vm", side_effect=export_with_progress) as export:
                with patch("chromeos_vm.gui.threading.Thread") as thread_factory:
                    with patch("chromeos_vm.gui.messagebox.showinfo"):
                        app.export_backup()
                        thread_factory.assert_called_once()
                        self.assertEqual(thread_factory.call_args.kwargs["name"], "vm-studio-export")
                        thread_factory.call_args.kwargs["target"]()
                        export.assert_called_once()
                        self.assertEqual(export.call_args.kwargs["progress"], app._queue_task_progress)
                        app.root.after.assert_called_once()
                        app.root.after.call_args.args[1]()
        app._show_task_progress.assert_called_once_with("Preparing backup…")
        app._hide_task_progress.assert_called_once()
        app._set_backup_busy.assert_any_call(True)
        app._set_backup_busy.assert_any_call(False)

    def test_import_passes_progress_callback_to_background_worker(self):
        from types import SimpleNamespace

        app = self._make_app()
        restored = SimpleNamespace(name="restored-vm")
        with patch("chromeos_vm.gui.filedialog.askopenfilename", return_value="/tmp/source.zip"):
            with patch("chromeos_vm.gui.simpledialog.askstring", return_value=""):
                def import_with_progress(manager, source, name, progress=None):
                    self.assertIsNotNone(progress)
                    progress("Restoring disks", 50, 100)
                    return restored
                with patch("chromeos_vm.gui.import_vm", side_effect=import_with_progress) as importer:
                    with patch("chromeos_vm.gui.threading.Thread") as thread_factory:
                        with patch("chromeos_vm.gui.messagebox.showinfo"):
                            app.import_backup()
                            thread_factory.assert_called_once()
                            self.assertEqual(thread_factory.call_args.kwargs["name"], "vm-studio-import")
                            thread_factory.call_args.kwargs["target"]()
                            importer.assert_called_once()
                            self.assertEqual(importer.call_args.kwargs["progress"], app._queue_task_progress)
                            app.root.after.assert_called_once()
                            app.root.after.call_args.args[1]()
        app._show_task_progress.assert_called_once_with("Validating backup…")
        app._hide_task_progress.assert_called_once()
        app._set_backup_busy.assert_any_call(True)
        app._set_backup_busy.assert_any_call(False)


class SnapshotUITests(unittest.TestCase):
    def test_prepare_snapshot_explains_native_bochs_suspend_workflow(self):
        from types import SimpleNamespace

        app = ChromeOSVMStudio.__new__(ChromeOSVMStudio)
        app.root = Mock()
        app.manager = Mock()
        app.status = Mock()
        app.selected_name = Mock(return_value="dos-test")
        app.manager.prepare_snapshot.return_value = Path("/private/vms/dos-test/snapshots/checkpoint")
        app.manager.load.return_value = SimpleNamespace(
            memory_mib=512, disk_gib=8, secondary_disk_gib=2
        )
        with patch("chromeos_vm.gui.simpledialog.askstring", return_value="checkpoint"):
            with patch("chromeos_vm.gui.messagebox.showinfo") as info:
                app.prepare_snapshot()
        app.manager.prepare_snapshot.assert_called_once_with("dos-test", "checkpoint")
        message = info.call_args.args[1]
        self.assertIn("Suspend", message)
        self.assertIn("F7", message)
        self.assertIn("Shift+S", message)
        self.assertIn("/private/vms/dos-test/snapshots/checkpoint", message)
        self.assertIn("10 GiB", message)


class CloneUITests(unittest.TestCase):
    def test_clone_prompts_for_name_and_runs_copy_off_the_tk_thread(self):
        from types import SimpleNamespace

        app = ChromeOSVMStudio.__new__(ChromeOSVMStudio)
        app.root = Mock()
        app.manager = Mock()
        app.status = Mock()
        app.selected_name = Mock(return_value="source-vm")
        app.refresh = Mock()
        app.table = Mock()
        app._set_backup_busy = Mock()
        app._show_task_progress = Mock()
        app._hide_task_progress = Mock()
        cloned = SimpleNamespace(name="source-copy")

        with patch("chromeos_vm.gui.simpledialog.askstring", return_value="source-copy") as ask:
            def clone_with_progress(manager, source, target, progress=None):
                self.assertIsNotNone(progress)
                progress("Creating backup", 50, 100)
                return cloned

            with patch("chromeos_vm.gui.clone_vm", side_effect=clone_with_progress) as clone:
                with patch("chromeos_vm.gui.threading.Thread") as thread_factory:
                    with patch("chromeos_vm.gui.messagebox.showinfo"):
                        app.clone_selected_vm()
                        ask.assert_called_once()
                        thread_factory.assert_called_once()
                        self.assertTrue(thread_factory.call_args.kwargs["daemon"])
                        self.assertEqual(
                            thread_factory.call_args.kwargs["name"], "vm-studio-clone"
                        )
                        worker = thread_factory.call_args.kwargs["target"]
                        worker()
                        clone.assert_called_once()
                        progress_callback = clone.call_args.kwargs["progress"]
                        self.assertTrue(callable(progress_callback))
                        self.assertEqual(progress_callback.__name__, "_queue_task_progress")
                        self.assertEqual(app.root.after.call_count, 2)
                        progress_update = app.root.after.call_args_list[0].args[1]
                        finish = app.root.after.call_args_list[1].args[1]
                        progress_update()
                        finish()

        app._set_backup_busy.assert_any_call(True)
        app._set_backup_busy.assert_any_call(False)
        app._show_task_progress.assert_called_once_with("Preparing clone…")
        app._hide_task_progress.assert_called_once()
        app.refresh.assert_called_once()
        app.table.selection_set.assert_called_once_with("source-copy")


if __name__ == "__main__":
    unittest.main()
