"""System and cross-platform checks for Cookworm.

These tests cover OS default game paths, config I/O under a temporary HOME,
CLI auto-define against a stub BookWorm folder, link opening, and a Tk icon
smoke test.
"""

import importlib
import os
from os import path as op
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cookworm import config_io, gui, info, utils


CRLF = "\r\n"
FILE_ENC = "iso 8859-15"
REAL_HOME = Path.home()
REAL_CONFIG = REAL_HOME / ".cookworm" / "config.yaml"
SUPPORTED_SYSTEMS = ("Windows", "Linux", "Darwin")


def write_game_text(path, text):
    """Write a BookWorm game file with ISO-8859-15 encoding."""
    with open(path, "w", encoding=FILE_ENC, newline="") as handle:
        handle.write(text)


def read_game_bytes(path):
    """Read a game file as raw bytes."""
    with open(path, "rb") as handle:
        return handle.read()


def make_stub_game(folder, wordlist_text, popdefs_text):
    """Create a stub BookWorm folder with the two game files."""
    os.makedirs(folder, exist_ok=True)
    write_game_text(op.join(folder, utils.WORDLIST_FILE), wordlist_text)
    write_game_text(op.join(folder, utils.POPDEFS_FILE), popdefs_text)


def backup_names(folder, prefix):
    """Return backup file names in folder that start with prefix and end in .bak."""
    found = []
    for name in os.listdir(folder):
        if name.startswith(prefix) and name.endswith(".bak"):
            found.append(name)
    return found


def cookworm_command():
    """Return the pip-installed cookworm console script."""
    found = shutil.which("cookworm")
    if found:
        return [found]
    sibling = op.join(op.dirname(sys.executable), "cookworm")
    if op.exists(sibling):
        return [sibling]
    raise AssertionError(
        "cookworm console script is not installed; install with pip install ."
    )


def repo_src_cookworm():
    """Return the repo src/cookworm directory, if this file lives in a checkout."""
    return op.abspath(op.join(op.dirname(__file__), "..", "src", "cookworm"))


def assert_installed_package(testcase):
    """Fail unless cookworm was imported from site-packages, not the checkout."""
    import cookworm

    package_file = op.abspath(cookworm.__file__)
    normalized = package_file.replace("\\", "/")
    testcase.assertIn(
        "site-packages",
        normalized,
        "cookworm.__file__ is not under site-packages: " + package_file,
    )
    src_dir = repo_src_cookworm().replace("\\", "/")
    testcase.assertFalse(
        normalized.startswith(src_dir),
        "cookworm.__file__ resolved to the repo src directory: " + package_file,
    )
    testcase.assertNotIn("/src/cookworm/", normalized)


def isolated_env(home):
    """Copy the process environment with HOME pointed at a temporary directory."""
    env = dict(os.environ)
    env["HOME"] = home
    env["USERPROFILE"] = home
    return env


def real_config_snapshot():
    """Return (exists, mtime, bytes) for the real ~/.cookworm/config.yaml."""
    if not REAL_CONFIG.exists():
        return (False, None, None)
    return (True, REAL_CONFIG.stat().st_mtime, REAL_CONFIG.read_bytes())


GUI_ASKED = []
GUI_PICKED_PATH = ""


def fake_askdirectory(**kwargs):
    """Record a GUI directory prompt and return the stub path chosen for the test."""
    GUI_ASKED.append(kwargs)
    return GUI_PICKED_PATH


def tk_unavailable_reason():
    """Return a skip reason if Tk cannot run, otherwise None."""
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        return "headless Linux without DISPLAY"
    try:
        import tkinter as tk
    except ImportError:
        return "tkinter is not available"
    try:
        root = tk.Tk()
        root.withdraw()
        root.update_idletasks()
        root.destroy()
    except tk.TclError as err:
        return "Tk failed to initialize: " + str(err)
    return None


def os_bookworm_path(system, home, windows_root, program_files_name):
    """Return a BookWorm folder for the given OS and Program Files name."""
    if system == "Windows":
        return op.join(
            windows_root,
            program_files_name,
            "PopCap Games",
            "BookWorm Deluxe",
        )
    return op.join(
        home,
        ".wine",
        "drive_c",
        program_files_name,
        "PopCap Games",
        "BookWorm Deluxe",
    )


class GamePathResolutionTests(unittest.TestCase):
    """Config path wins when valid; otherwise OS Program Files folders are used."""

    def setUp(self):
        self._real_snapshot = real_config_snapshot()
        self._old_home = os.environ.get("HOME")
        self._old_userprofile = os.environ.get("USERPROFILE")
        self._tmpdir = tempfile.TemporaryDirectory()
        self.home = self._tmpdir.name
        self.windows_root = op.join(self.home, "windows-drive")
        os.makedirs(self.windows_root)
        os.environ["HOME"] = self.home
        os.environ["USERPROFILE"] = self.home
        self.config_io = importlib.reload(config_io)
        self.config_io.game_path_specified = None

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        if self._old_userprofile is None:
            os.environ.pop("USERPROFILE", None)
        else:
            os.environ["USERPROFILE"] = self._old_userprofile
        importlib.reload(config_io)
        self._tmpdir.cleanup()
        self.assertEqual(real_config_snapshot(), self._real_snapshot)

    def stub_os_install(self, system, program_files_name):
        path = os_bookworm_path(system, self.home, self.windows_root, program_files_name)
        make_stub_game(path, "aardvark" + CRLF, CRLF)
        return path

    def patch_os(self, system):
        system_patch = patch("cookworm.utils.platform.system", return_value=system)
        drive_patch = patch(
            "cookworm.utils.windows_drive_root",
            return_value=Path(self.windows_root),
        )
        return system_patch, drive_patch

    def test_os_candidates_include_both_program_files_folders(self):
        for system in SUPPORTED_SYSTEMS:
            system_patch, drive_patch = self.patch_os(system)
            with system_patch, drive_patch:
                candidates = [str(path) for path in utils.os_game_path_candidates()]
            expected = [
                os_bookworm_path(system, self.home, self.windows_root, "Program Files"),
                os_bookworm_path(
                    system, self.home, self.windows_root, "Program Files (x86)"
                ),
            ]
            self.assertEqual(candidates, expected)

    def test_valid_config_path_wins(self):
        stored = op.join(self.home, "stored-game")
        make_stub_game(stored, "aardvark" + CRLF, CRLF)
        self.stub_os_install(platform.system(), "Program Files")
        self.config_io.save_config({"gamePath": stored})
        loaded = self.config_io.load_config()
        self.assertEqual(loaded["gamePath"], stored)

    def test_invalid_config_falls_back_to_os_program_files(self):
        missing = op.join(self.home, "missing-config-game")
        self.config_io.save_config({"gamePath": missing})
        for system in SUPPORTED_SYSTEMS:
            for program_files_name in ("Program Files", "Program Files (x86)"):
                with self.subTest(system=system, folder=program_files_name):
                    for name in ("Program Files", "Program Files (x86)"):
                        path = os_bookworm_path(
                            system, self.home, self.windows_root, name
                        )
                        if op.exists(path):
                            shutil.rmtree(path)
                    expected = self.stub_os_install(system, program_files_name)
                    system_patch, drive_patch = self.patch_os(system)
                    with system_patch, drive_patch:
                        loaded = self.config_io.load_config()
                    self.assertEqual(Path(loaded["gamePath"]), Path(expected))

    def test_no_valid_path_returns_empty(self):
        missing = op.join(self.home, "missing-config-game")
        self.config_io.save_config({"gamePath": missing})
        for system in SUPPORTED_SYSTEMS:
            with self.subTest(system=system):
                system_patch, drive_patch = self.patch_os(system)
                with system_patch, drive_patch:
                    loaded = self.config_io.load_config()
                    found = utils.find_os_game_path()
                self.assertIsNone(found)
                self.assertEqual(loaded["gamePath"], "")
                self.assertFalse(utils.is_game_path_valid(loaded["gamePath"]))


class ConfigIoTests(unittest.TestCase):
    """Load and save ~/.cookworm/config.yaml under a temporary HOME."""

    def setUp(self):
        self._real_snapshot = real_config_snapshot()
        self._old_home = os.environ.get("HOME")
        self._old_userprofile = os.environ.get("USERPROFILE")
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["HOME"] = self._tmpdir.name
        os.environ["USERPROFILE"] = self._tmpdir.name
        self.config_io = importlib.reload(config_io)
        self.config_io.game_path_specified = None

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        if self._old_userprofile is None:
            os.environ.pop("USERPROFILE", None)
        else:
            os.environ["USERPROFILE"] = self._old_userprofile
        importlib.reload(config_io)
        self._tmpdir.cleanup()
        self.assertEqual(real_config_snapshot(), self._real_snapshot)

    def test_config_file_lives_under_temporary_home(self):
        expected = Path(self._tmpdir.name, ".cookworm", "config.yaml")
        self.assertEqual(Path(self.config_io.CONFIG_FILE), expected)
        self.assertFalse(str(self.config_io.CONFIG_FILE).startswith(str(REAL_HOME) + os.sep))

    def test_load_config_without_file_resolves_or_stays_empty(self):
        loaded = self.config_io.load_config()
        self.assertIn("gamePath", loaded)
        self.assertFalse(Path(self.config_io.CONFIG_FILE).exists())
        if loaded["gamePath"]:
            self.assertTrue(utils.is_game_path_valid(loaded["gamePath"]))

    def test_save_and_load_config_round_trip(self):
        game = op.join(self._tmpdir.name, "game")
        make_stub_game(game, "aardvark" + CRLF + "house" + CRLF, CRLF)
        self.config_io.save_config({"gamePath": game})
        config_path = Path(self.config_io.CONFIG_FILE)
        self.assertTrue(config_path.exists())
        self.assertEqual(config_path.parent, Path(self._tmpdir.name, ".cookworm"))
        saved_text = config_path.read_text(encoding=self.config_io.CONFIG_ENC)
        self.assertIn("gamePath", saved_text)
        self.assertIn(game, saved_text)
        loaded = self.config_io.load_config()
        self.assertEqual(loaded["gamePath"], game)
        self.assertEqual(real_config_snapshot(), self._real_snapshot)


class CliAutoDefineTests(unittest.TestCase):
    """CLI end-to-end auto-define against a stub game folder."""

    def test_auto_define_stub_game_preserves_encoding_and_backups(self):
        snapshot = real_config_snapshot()
        with tempfile.TemporaryDirectory() as home:
            game = op.join(home, "stub-game")
            wordlist = "aardvark" + CRLF + "house" + CRLF
            popdefs = CRLF
            make_stub_game(game, wordlist, popdefs)
            old_stamp = info.INITIAL_COMMIT_TIMESTAMP - 100
            os.utime(op.join(game, utils.WORDLIST_FILE), (old_stamp, old_stamp))
            os.utime(op.join(game, utils.POPDEFS_FILE), (old_stamp, old_stamp))

            result = subprocess.run(
                cookworm_command() + ["-P", game, "-D"],
                cwd=home,
                env=isolated_env(home),
                capture_output=True,
                timeout=180,
            )
            stdout = result.stdout.decode(FILE_ENC, errors="replace")
            stderr = result.stderr.decode(FILE_ENC, errors="replace")
            self.assertEqual(
                result.returncode,
                0,
                "cookworm exited with an error.\nstdout:\n" + stdout + "\nstderr:\n" + stderr,
            )

            popdefs_bytes = read_game_bytes(op.join(game, utils.POPDEFS_FILE))
            wordlist_bytes = read_game_bytes(op.join(game, utils.WORDLIST_FILE))
            popdefs_text = popdefs_bytes.decode(FILE_ENC)
            wordlist_text = wordlist_bytes.decode(FILE_ENC)

            self.assertIn(b"\r\n", popdefs_bytes)
            self.assertNotIn(b"\n", popdefs_bytes.replace(b"\r\n", b""))
            self.assertIn(b"\r\n", wordlist_bytes)
            self.assertNotIn(b"\n", wordlist_bytes.replace(b"\r\n", b""))

            self.assertTrue(popdefs_text.startswith("AARDVARK\t("))
            self.assertIn("termites", popdefs_text)
            self.assertNotIn("HOUSE\t", popdefs_text)
            unpacked = utils.unpack_wordlist(wordlist_text)
            self.assertEqual(unpacked, ["aardvark", "house"])

            wordlist_backups = backup_names(game, utils.WORDLIST_FILE)
            popdefs_backups = backup_names(game, utils.POPDEFS_FILE)
            self.assertTrue(wordlist_backups, "wordlist .bak backup was not created")
            self.assertTrue(popdefs_backups, "popdefs .bak backup was not created")
            self.assertEqual(
                read_game_bytes(op.join(game, wordlist_backups[0])),
                wordlist.encode(FILE_ENC),
            )
            self.assertEqual(
                read_game_bytes(op.join(game, popdefs_backups[0])),
                popdefs.encode(FILE_ENC),
            )

            temp_config = Path(home, ".cookworm", "config.yaml")
            if temp_config.exists():
                self.assertTrue(str(temp_config).startswith(home))
            self.assertEqual(real_config_snapshot(), snapshot)

    def test_cli_exits_cleanly_when_no_valid_path(self):
        snapshot = real_config_snapshot()
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run(
                cookworm_command() + ["-b"],
                cwd=home,
                env=isolated_env(home),
                capture_output=True,
                timeout=60,
            )
            stdout = result.stdout.decode("utf-8", errors="replace")
            stderr = result.stderr.decode("utf-8", errors="replace")
            combined = stdout + stderr
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", combined)
            self.assertIn("Game path not found", combined)
            self.assertIn("Try specifying the game path manually", combined)
            self.assertEqual(real_config_snapshot(), snapshot)


class InstalledPackageTests(unittest.TestCase):
    """Confirm the pip-installed package is what the tests and CLI actually run."""

    def test_cookworm_file_resolves_to_site_packages(self):
        assert_installed_package(self)

    def test_help_and_module_help_from_outside_checkout(self):
        assert_installed_package(self)
        with tempfile.TemporaryDirectory() as tmp:
            commands = (
                cookworm_command() + ["--help"],
                [sys.executable, "-m", "cookworm", "--help"],
            )
            for command in commands:
                result = subprocess.run(
                    command,
                    cwd=tmp,
                    capture_output=True,
                    timeout=60,
                )
                stdout = result.stdout.decode("utf-8", errors="replace")
                stderr = result.stderr.decode("utf-8", errors="replace")
                self.assertEqual(
                    result.returncode,
                    0,
                    " ".join(command) + " failed.\nstdout:\n" + stdout + "\nstderr:\n" + stderr,
                )
                self.assertIn("BookWorm Deluxe", stdout)
                self.assertIn("--game-path", stdout)

    def test_console_script_auto_define_from_outside_checkout(self):
        assert_installed_package(self)
        snapshot = real_config_snapshot()
        with tempfile.TemporaryDirectory() as home:
            game = op.join(home, "stub-game")
            make_stub_game(game, "aardvark" + CRLF + "house" + CRLF, CRLF)
            result = subprocess.run(
                cookworm_command() + ["-P", game, "-D"],
                cwd=home,
                env=isolated_env(home),
                capture_output=True,
                timeout=180,
            )
            stdout = result.stdout.decode(FILE_ENC, errors="replace")
            stderr = result.stderr.decode(FILE_ENC, errors="replace")
            self.assertEqual(
                result.returncode,
                0,
                "cookworm -P stub -D failed.\nstdout:\n" + stdout + "\nstderr:\n" + stderr,
            )
            popdefs_text = read_game_bytes(op.join(game, utils.POPDEFS_FILE)).decode(FILE_ENC)
            self.assertTrue(popdefs_text.startswith("AARDVARK\t("))
            self.assertIn("termites", popdefs_text)
            self.assertNotIn("HOUSE\t", popdefs_text)
            self.assertEqual(real_config_snapshot(), snapshot)


class LinkOpeningTests(unittest.TestCase):
    """open_link should use webbrowser on macOS and unfrozen runs."""

    def test_open_link_uses_webbrowser_not_linux_frozen_branch(self):
        url = "https://github.com/thelabcat/cookworm"
        with patch("cookworm.gui.webbrowser.open", return_value=True) as mock_open:
            with patch("cookworm.gui.subprocess.Popen") as mock_popen:
                opened = gui.open_link(url)
        mock_open.assert_called_once_with(url)
        mock_popen.assert_not_called()
        self.assertTrue(opened)

    def test_unfrozen_or_non_linux_takes_webbrowser_path(self):
        frozen = bool(getattr(sys, "frozen", False))
        linux_frozen = sys.platform.startswith("linux") and frozen
        self.assertFalse(
            linux_frozen,
            "These CI tests run unfrozen, so the Linux frozen opener must stay unused",
        )


class GuiSmokeTests(unittest.TestCase):
    """Initialize Tk and apply the PNG window icon when a display is available."""

    def test_iconphoto_with_png_icon(self):
        reason = tk_unavailable_reason()
        if reason:
            self.skipTest(reason)

        import tkinter as tk

        self.assertTrue(op.exists(info.ICON_PATH), "PNG icon is missing: " + info.ICON_PATH)
        root = tk.Tk()
        try:
            root.withdraw()
            icon = tk.PhotoImage(file=info.ICON_PATH)
            root.iconphoto(True, icon)
            root.update_idletasks()
            self.assertGreater(icon.width(), 0)
            self.assertGreater(icon.height(), 0)
        finally:
            root.destroy()

    def test_gui_asks_for_path_when_none_is_valid(self):
        reason = tk_unavailable_reason()
        if reason:
            self.skipTest(reason)

        snapshot = real_config_snapshot()
        old_home = os.environ.get("HOME")
        old_userprofile = os.environ.get("USERPROFILE")
        GUI_ASKED.clear()
        with tempfile.TemporaryDirectory() as home:
            stub = op.join(home, "picked-game")
            make_stub_game(stub, "aardvark" + CRLF, CRLF)
            os.environ["HOME"] = home
            os.environ["USERPROFILE"] = home
            importlib.reload(config_io)
            config_io.game_path_specified = None
            global GUI_PICKED_PATH
            GUI_PICKED_PATH = stub
            editor = None

            try:
                with patch("cookworm.gui.config_io", config_io):
                    with patch("cookworm.gui.filedialog.askdirectory", fake_askdirectory):
                        with patch("cookworm.gui.Editor.mainloop", return_value=None):
                            editor = gui.Editor()
                self.assertTrue(GUI_ASKED, "GUI did not ask for a game directory")
                self.assertEqual(editor.game_path, stub)
            finally:
                if editor is not None:
                    editor.destroy()
                if old_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old_home
                if old_userprofile is None:
                    os.environ.pop("USERPROFILE", None)
                else:
                    os.environ["USERPROFILE"] = old_userprofile
                importlib.reload(config_io)
                self.assertEqual(real_config_snapshot(), snapshot)


if __name__ == "__main__":
    unittest.main()
