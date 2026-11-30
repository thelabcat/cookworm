"""Smoke test the built Cookworm EXE or Linux executable. Fails loudly if off.

Usage: python .github/scripts/smoke_test_exe.py dist-exe/cookworm-win-x86_64.exe
       xvfb-run -a python .github/scripts/smoke_test_exe.py dist-exe/cookworm-linux-x86_64

1. Runs the program in command line mode on a tiny fake game folder, with no
   internet and with no NLTK data folder anywhere but inside the program, and
   checks that it wrote the right definitions. This proves wordnet and the word
   frequency list were bundled and are found at run time.
   (The Windows EXE is windowed, so it has no console output. We check files.)
2. Checks that the version it reports is the one in pyproject.toml (read from
   the package metadata, which has to be bundled).
3. All internet traffic is pointed at a trap on this computer. The Linux
   executable never tries to download wordnet, so the trap must stay empty.
   The Windows EXE does try, fails against the trap, and must then fall back to
   its bundled wordnet, which the CLI test above has already proven works.
4. Starts it as a GUI, in a stub BookWorm folder (empty wordlist.txt and
   popdefs.txt), and checks that the Cookworm window really opens.
5. On Linux, drives the Help menu to "Report an issue", with a fake browser
   that records the LD_LIBRARY_PATH it was started with. A bundled program has
   its own libraries on that path, and the browser must get the user's one.

To run the same checks inside another system (for example a Fedora container
with no network), set COOKWORM_TEST_RUNNER to the command that starts it, e.g.
"bwrap --unshare-net --ro-bind /path/to/rootfs / --dev /dev --proc /proc
--bind /tmp /tmp". It is put in front of every command that starts the program.

S.D.G.
"""

import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

CR_LF = "\r\n"
IS_WINDOWS = os.name == "nt"
EXPECT_DOWNLOAD_TRY = IS_WINDOWS
"""Does this program try to download wordnet at startup? (Only the Windows EXE)"""
RUNNER = shlex.split(os.environ.get("COOKWORM_TEST_RUNNER", ""))
"""Command words to put in front of the program, if testing inside a container"""


class Trap:
    """A fake internet proxy on this computer. It counts connection attempts."""

    def __init__(self):
        self.hits = 0
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(16)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.watch, daemon=True).start()

    def watch(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            self.hits += 1
            conn.close()


def fresh_env(home: str, trap: Trap, extra: dict = None) -> dict:
    """An environment with no NLTK data outside the program, and all internet
    traffic sent to the trap. Home folders point somewhere empty."""
    env = dict(os.environ)
    env.pop("NLTK_DATA", None)
    env.pop("LD_LIBRARY_PATH", None)  # Only the tests that ask for one get one
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        env[key] = home
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env[key] = f"http://127.0.0.1:{trap.port}"
    env.pop("NO_PROXY", None)
    env.pop("no_proxy", None)
    env.pop("BROWSER", None)
    env.update(extra or {})
    return env


def read(path: str) -> str:
    with open(path, encoding="iso 8859-15") as f:
        return f.read()


def write(path: str, text: str) -> None:
    with open(path, "w", encoding="iso 8859-15", newline="") as f:
        f.write(text)


def cli_test(exe: str, home: str, trap: Trap) -> None:
    game = os.path.join(home, "game")
    os.makedirs(game)
    # "aardvark" is rare and has a wordnet definition. "house" is very common.
    # If the frequency list was missing, every word would count as rare and
    # house would get defined too.
    write(os.path.join(game, "wordlist.txt"), "aardvark" + CR_LF + "house" + CR_LF)
    write(os.path.join(game, "popdefs.txt"), CR_LF)

    result = subprocess.run(
        RUNNER + [exe, "-P", game, "-D"],
        env=fresh_env(home, trap),
        capture_output=True,
        timeout=180,
    )
    print("auto-define exit code:", result.returncode)
    popdefs = read(os.path.join(game, "popdefs.txt"))
    print("popdefs.txt now holds:", repr(popdefs))

    assert result.returncode == 0, "The program exited with an error: " + result.stderr.decode(errors="replace")
    assert popdefs.startswith("AARDVARK\t("), "aardvark was not auto-defined: wordnet is missing or broken"
    assert "termites" in popdefs, "aardvark's definition is not the wordnet one"
    assert "HOUSE" not in popdefs, "house was defined: the word frequency list is missing or broken"
    assert not os.path.exists(os.path.join(home, "nltk_data")), "The program downloaded wordnet instead of using its own copy"
    check_trap(trap)
    print("CLI test passed: wordnet and word frequencies both work offline.")


def check_trap(trap: Trap) -> None:
    """The Linux executable must never connect. The EXE may try, and fail."""
    print("connection attempts caught by the trap:", trap.hits)
    if not EXPECT_DOWNLOAD_TRY:
        assert trap.hits == 0, "The program tried to connect to the internet"


def wanted_version() -> str:
    """The version in pyproject.toml, which is run from the repo root"""
    import tomllib

    with open("pyproject.toml", "rb") as f:
        return tomllib.load(f)["project"]["version"]


def bundled_metadata_version(exe: str) -> str:
    """The version in the package metadata inside the program file"""
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(exe)
    for name in archive.toc:
        if name.lower().endswith("metadata") and "cookworm-" in name.lower():
            data = archive.extract(name)
            data = data[1] if isinstance(data, tuple) else data
            for line in data.decode().splitlines():
                if line.startswith("Version: "):
                    return line[len("Version: "):]
    return ""


def version_test(exe: str, home: str, trap: Trap) -> None:
    wanted = wanted_version()
    print("pyproject.toml version:", wanted)
    assert bundled_metadata_version(exe) == wanted, "The package metadata is missing from the program, or has the wrong version"
    if IS_WINDOWS:
        # A windowed program has no console to print the help to
        print("Windowed program: not running --help.")
    else:
        result = subprocess.run(RUNNER + [exe, "--help"], env=fresh_env(home, trap), capture_output=True, timeout=180)
        said = result.stdout.decode(errors="replace")
        assert ("Version " + wanted + ",") in said, "--help does not show the right version. It said: " + said
    print("Version test passed.")


def window_titles() -> list:
    """Titles of all visible top level windows (Windows only)"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    titles = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                titles.append(buf.value)
        return True

    user32.EnumWindows(collect, 0)
    return titles


def find_window() -> str:
    """The id of the Cookworm window, or an empty string (Linux only)"""
    found = subprocess.run(["xdotool", "search", "--name", "Cookworm"], capture_output=True, text=True)
    return found.stdout.split()[0] if found.stdout.split() else ""


def stop(proc: subprocess.Popen) -> None:
    """Kill the program and its children: onefile programs start a child"""
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        subprocess.run(["pkill", "-9", "-P", str(proc.pid)], capture_output=True)
        proc.kill()
    proc.wait()


def start_gui(exe: str, home: str, trap: Trap, extra_env: dict = None) -> subprocess.Popen:
    """Start the GUI on the stub BookWorm folder"""
    stub = os.path.join(home, "stub")
    if not os.path.exists(stub):
        os.makedirs(stub)
        write(os.path.join(stub, "wordlist.txt"), "")
        write(os.path.join(stub, "popdefs.txt"), "")
    return subprocess.Popen(RUNNER + [exe, "-P", stub], env=fresh_env(home, trap, extra_env))


def wait_for_window(proc: subprocess.Popen) -> str:
    """Wait until the Cookworm window is open. Returns its id on Linux."""
    deadline = time.time() + 60
    seen = []
    while time.time() < deadline:
        time.sleep(2)
        assert proc.poll() is None, "The program exited before its window opened"
        if IS_WINDOWS:
            seen = window_titles()
            if any(t in ("Cookworm", "*Cookworm") for t in seen):
                return ""
        else:
            window = find_window()
            if window:
                return window
    raise AssertionError("No Cookworm window after 60 s. Visible windows: " + repr(seen))


def gui_test(exe: str, home: str, trap: Trap) -> None:
    proc = start_gui(exe, home, trap)
    try:
        wait_for_window(proc)
        print("GUI test passed: the Cookworm window opened.")
    finally:
        stop(proc)


def link_test(exe: str, home: str, trap: Trap, library_path: str) -> None:
    """Click Help, Report an issue, and see what the browser was started with.

    Args:
        library_path (str): LD_LIBRARY_PATH to start the program with, or ""
            for none. The browser must see exactly this."""

    log = os.path.join(home, "browser.log")
    fake = os.path.join(home, "fakebrowser.sh")
    write(fake, '#!/bin/sh\necho "url=$1 LD=${LD_LIBRARY_PATH-unset}" >> "' + log + '"\n')
    os.chmod(fake, 0o755)

    extra = {"BROWSER": fake}
    if library_path:
        extra["LD_LIBRARY_PATH"] = library_path
    proc = start_gui(exe, home, trap, extra)
    try:
        window = wait_for_window(proc)
        time.sleep(3)  # Let it finish drawing before the keys arrive
        subprocess.run(["xdotool", "windowfocus", window], check=True)
        # F10 opens the menu bar, Right twice reaches Help, then down to
        # "How to use" and "Report an issue", and Return
        for keys in ("F10", "Right", "Right", "Down", "Down", "Return"):
            subprocess.run(["xdotool", "key", keys], check=True)
            time.sleep(0.5)
        deadline = time.time() + 20
        while time.time() < deadline and not os.path.exists(log):
            time.sleep(1)
        assert os.path.exists(log), "The browser was never started by the Report an issue link"
        said = read(log).strip()
        print("browser was started with:", said)
        wanted = "LD=" + (library_path or "unset")
        assert said.endswith(wanted), f"The browser got the wrong LD_LIBRARY_PATH. Wanted {wanted!r}."
        assert "/issues" in said, "The browser was given the wrong link"
    finally:
        stop(proc)
        if os.path.exists(log):
            os.remove(log)
    print(f"Link test passed (LD_LIBRARY_PATH {library_path or 'unset'}): the browser got the user's own.")


def main(exe: str) -> None:
    exe = os.path.abspath(exe)
    assert os.path.exists(exe), "No program at " + exe
    print("Testing", exe, os.path.getsize(exe), "bytes", "inside:" if RUNNER else "", " ".join(RUNNER))
    trap = Trap()
    with tempfile.TemporaryDirectory() as home:
        cli_test(exe, home, trap)
        version_test(exe, home, trap)
        if IS_WINDOWS or (os.environ.get("DISPLAY") and shutil.which("xdotool")):
            gui_test(exe, home, trap)
            if not IS_WINDOWS:
                link_test(exe, home, trap, "/test/user/libs")
                link_test(exe, home, trap, "")
        else:
            sys.exit("No display or no xdotool: cannot test the GUI. On Linux, run under xvfb-run with xdotool installed.")
        check_trap(trap)
    print("All smoke tests passed.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
