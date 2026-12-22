"""Installs CUTIQ into this folder. Standard library only; run by the launchers through uv.

Downloads (all pinned and checked against known fingerprints): Python packages from pypi.org and Electron from github.com.
Nothing is written outside this folder except the shortcut. Running it again repairs or updates the installation.
"""
import argparse, base64, hashlib, os, platform, shutil, stat, subprocess, sys, tempfile, time, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV, RUNTIME = ROOT / ".venv", ROOT / ".runtime"
WIN, MAC = platform.system() == "Windows", platform.system() == "Darwin"
ELECTRON = "45.8.2"
SHA = {"win32-x64": "995589212d0daceb6e37e828dcc565765c343aba9bf2b7acbc4f912c8b1be3b3",
       "darwin-arm64": "4b70082b29acbb746d1a0d4f20290ca7f988f2c07a29a2082b2b3b88bac79b1e",
       "linux-x64": "fac4e412c83c71d4fe78c098aba46486db84e76e7511bce28dfe914ee2c737a3"}
NEED_GB = 5


def die(msg):
    print(f"\nInstallation stopped: {msg}\nSee TROUBLESHOOTING.md. You can run the installer again; finished parts are kept.")
    sys.exit(1)


def target():
    m = platform.machine().lower()
    if WIN and m in ("amd64", "x86_64", "arm64"):
        return "win32-x64"
    if MAC and m == "arm64":
        if int(platform.mac_ver()[0].split(".")[0]) < 15:
            die("CUTIQ needs macOS 15 (Sequoia) or newer. Every Mac with an M1 chip or newer can update to it.")
        return "darwin-arm64"
    if MAC:
        die("Intel Macs are not supported: the AI components have no current version for them. A Mac with an M1 chip or newer is needed.")
    if platform.system() == "Linux" and m == "x86_64":
        return "linux-x64"
    die(f"this kind of computer is not supported ({platform.system()} {m}).")


def electron_bin():
    return RUNTIME / "electron" / ("electron.exe" if WIN else "Electron.app/Contents/MacOS/Electron" if MAC else "electron")


def fetch(url, out, sha):
    for attempt in range(4):
        try:
            h, got, last = hashlib.sha256(), 0, -1
            with urllib.request.urlopen(url, timeout=60) as r, open(out, "wb") as f:
                n = int(r.headers.get("Content-Length") or 0)
                while b := r.read(1 << 20):
                    f.write(b); h.update(b); got += len(b)
                    if n and got * 10 // n != last:
                        last = got * 10 // n
                        print(f"   {got / 1e6:.0f} of {n / 1e6:.0f} MB", flush=True)
            if h.hexdigest() != sha:
                raise OSError("the downloaded file is damaged")
            return
        except OSError as e:
            if attempt == 3:
                die(f"could not download {url.split('/')[2]} ({e}). Check the internet connection.")
            time.sleep(2 ** attempt)


def unzip(src, dst):
    """Keeps links and permissions, which macOS apps need, and refuses paths that leave the folder."""
    with zipfile.ZipFile(src) as z:
        for i in z.infolist():
            p = dst / i.filename
            if not Path(os.path.abspath(p)).is_relative_to(dst):
                raise OSError("unexpected path in archive")
            mode = i.external_attr >> 16
            if stat.S_ISLNK(mode):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.symlink_to(z.read(i).decode())
            else:
                z.extract(i, dst)
                if mode and not i.is_dir() and not WIN:
                    p.chmod(mode & 0o777)


def packages(uv):
    print("1/3  Video engine and AI libraries (about 450 MB to download)", flush=True)
    py = VENV / ("Scripts/python.exe" if WIN else "bin/python")
    lock = ROOT / "engine" / "requirements.lock"
    want = hashlib.sha256(lock.read_bytes()).hexdigest()
    ready = VENV / ".cutiq-ready"
    if py.exists() and ready.exists() and ready.read_text() == want:
        return print("   already installed")
    env = dict(os.environ, UV_CACHE_DIR=str(RUNTIME / "cache"), UV_PYTHON_INSTALL_DIR=str(RUNTIME / "python"), **({"MACOSX_DEPLOYMENT_TARGET": "15.0"} if MAC else {}))
    ready.unlink(missing_ok=True)
    for a in (["venv", "--clear", "--python", "3.12", str(VENV)], ["pip", "install", "--python", str(py), "--require-hashes", "--only-binary", ":all:", "-r", str(lock)]):
        if subprocess.run([uv, *a], env=env).returncode:
            die("the engine could not be installed. Check the internet connection and free disk space.")
    if subprocess.run([str(py), "-c", "import cutiq_engine.service"], cwd=ROOT / "engine").returncode:
        die("the engine was installed but does not start.")
    ready.write_text(want)
    shutil.rmtree(RUNTIME / "cache", ignore_errors=True)


def shell(t):
    print("2/3  App window (Electron, about 120 MB)", flush=True)
    mark = RUNTIME / "electron" / ".version"
    if mark.exists() and mark.read_text() == ELECTRON and electron_bin().exists():
        return print("   already installed")
    RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RUNTIME) as d:
        z, new = Path(d) / "e.zip", Path(d) / "electron"
        fetch(f"https://github.com/electron/electron/releases/download/v{ELECTRON}/electron-v{ELECTRON}-{t}.zip", z, SHA[t])
        unzip(z, new)
        (new / ".version").write_text(ELECTRON)
        shutil.rmtree(RUNTIME / "electron", ignore_errors=True)
        new.rename(RUNTIME / "electron")


def shortcut(where=None):
    print("3/3  Shortcut", flush=True)
    exe, app, icon = electron_bin(), ROOT / "app", ROOT / "app" / "electron"
    if WIN:
        ps = """$d = if ($env:CQ_DIR) { $env:CQ_DIR } else { [Environment]::GetFolderPath('Desktop') }
$l = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'CUTIQ.lnk'))
$l.TargetPath = $env:CQ_EXE; $l.Arguments = '"' + $env:CQ_APP + '"'; $l.WorkingDirectory = $env:CQ_ROOT; $l.IconLocation = $env:CQ_ICON; $l.Save()"""
        env = dict(os.environ, CQ_DIR=str(where or ""), CQ_EXE=str(exe), CQ_APP=str(app), CQ_ROOT=str(ROOT), CQ_ICON=str(icon / "icon.ico"))
        ok = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(ps.encode("utf-16-le")).decode()], env=env).returncode == 0
        print("   CUTIQ is on your desktop" if ok else "   No desktop shortcut could be made. Start CUTIQ with 'Start CUTIQ (Windows).bat'.")
    elif MAC:
        a = Path(where or Path.home() / "Applications") / "CUTIQ.app"
        b = a / "Contents" / "MacOS" / "CUTIQ"
        b.parent.mkdir(parents=True, exist_ok=True)
        (a / "Contents" / "Resources").mkdir(exist_ok=True)
        import plistlib, shlex
        (a / "Contents" / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleName="CUTIQ", CFBundleIdentifier="local.cutiq.launcher", CFBundleExecutable="CUTIQ", CFBundlePackageType="APPL", CFBundleIconFile="icon", NSMicrophoneUsageDescription="CUTIQ records voice-overs when you press the record button.")))
        if subprocess.run(["sips", "-s", "format", "icns", str(icon / "icon.png"), "--out", str(a / "Contents" / "Resources" / "icon.icns")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            print("   (the default icon is used)")
        b.write_text(f"#!/bin/sh\nexec {shlex.quote(str(exe))} {shlex.quote(str(app))}\n")
        b.chmod(0o755)
        print(f"   CUTIQ is in {a.parent}")
    else:
        d = Path(where or Path.home() / ".local/share/applications")
        d.mkdir(parents=True, exist_ok=True)
        (d / "cutiq.desktop").write_text(f'[Desktop Entry]\nType=Application\nName=CUTIQ\nExec="{exe}" "{app}"\nIcon={icon / "icon.png"}\nCategories=AudioVideo;Video;\n')
        print(f"   CUTIQ is in the application menu")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--uv", required=True)
    a.add_argument("--shortcut-dir")
    a = a.parse_args()
    t = target()
    free = shutil.disk_usage(ROOT).free / 1e9
    print(f"Installing CUTIQ in {ROOT}\n")
    if not (VENV / ".cutiq-ready").exists() and free < NEED_GB:
        die(f"{NEED_GB} GB of free disk space is needed, {free:.1f} GB is available.")
    packages(a.uv)
    shell(t)
    shortcut(a.shortcut_dir)
    print("\nCUTIQ is installed.")


if __name__ == "__main__":
    main()
