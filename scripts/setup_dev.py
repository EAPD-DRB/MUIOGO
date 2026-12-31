#!/usr/bin/env python3
"""
MUIOGO Cross-Platform Development Setup Script

Sets up a complete development environment for MUIOGO:
  1. Creates or validates a Python virtual environment (venv)
  2. Installs Python dependencies from requirements.txt
  3. Installs the solvers (GLPK, CBC) that are missing: ready-made programs, no password needed
  4. Installs demo data (downloads from release asset if not cached locally; can be skipped)
  5. Runs post-setup verification checks

Usage:
    python scripts/setup_dev.py          # full setup
    python scripts/setup_dev.py --no-demo-data
    python scripts/setup_dev.py --check  # verification only (skip install)
    python scripts/setup_dev.py --venv-dir ~/my-envs/muiogo
    python scripts/setup_dev.py --force-demo-data --yes

Supports: macOS, Linux, Windows

Python support: >=3.11 and <3.13 (recommended: 3.12)

Default venv location: <project root>/.venv (matches the uv installer and start scripts)
"""

import argparse
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import textwrap
import venv
import zipfile
from pathlib import Path
import urllib.request
import tempfile

# ──────────────────────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_DIR = (PROJECT_ROOT / ".venv").resolve()
REQUIREMENTS = PROJECT_ROOT / "requirements.txt"
ENV_FILE = PROJECT_ROOT / ".env"
# Where the ready-made solvers go on macOS and Linux: one copy for every MUIOGO of this
# user. Not in the project .venv, because 'uv sync' removes what is not in uv.lock.
SOLVERS_DIR = Path.home() / ".local" / "opt"
SYSTEM = platform.system()  # 'Darwin', 'Linux', 'Windows'
MIN_PYTHON = (3, 11)
MAX_PYTHON = (3, 13)  # exclusive
DATA_STORAGE_DIR = PROJECT_ROOT / "WebAPP" / "DataStorage"
DEMO_DATA_ARCHIVE = PROJECT_ROOT / "assets" / "demo-data" / "CLEWs.Demo.zip"
DEMO_DATA_ARCHIVE_SHA256 = "db92d380b0448f767c4ba56eea5c79b14bcae8fbf8e05a6a0d92d5345bb742c1"
DEMO_DATA_ARCHIVE_URL = (
    "https://github.com/EAPD-DRB/MUIOGO/releases/download/demo-data/CLEWs.Demo.zip"
)
DEMO_DATA_REQUIRED_DIRS = [DATA_STORAGE_DIR / "CLEWs Demo"]
DEMO_DATA_MARKER = DATA_STORAGE_DIR / ".demo_data_installed.json"
# macOS and Linux: the CBC project's own ready-made programs, with the checksums it shows.
_CBC_VERSION = "2.10.13"
_CBC_URL = (
    f"https://github.com/coin-or/Cbc/releases/download/releases%2F{_CBC_VERSION}/"
    f"Cbc-releases.{_CBC_VERSION}-{{build}}.tar.gz"
)
_CBC_BUILDS = {
    ("Darwin", "arm64"): (
        "arm64-macos14-gcc1340",
        "aa5c643222c6fe45c8c11448a5f4d9d5d788e0fbe23c730442bf7c61adffc479",
    ),
    ("Darwin", "x86_64"): (
        "x86_64-macos15-clang170",
        "71c619cdc28d5885f037b7b7af5ecfbda2d3ff2ed4b492aa487e70cfced2f445",
    ),
    ("Linux", "x86_64"): (
        "x86_64-ubuntu22-gcc1140-static",
        "86d52bb5634203826f213a09cba83394623a1c44eecc75caed2a553a9ac642fa",
    ),
}
# GLPK publishes no ready-made programs for macOS and Linux; this package on PyPI has them.
_GLPK_REQUIREMENT = """cmeel-glpk==5.0 \\
    --hash=sha256:d52362239f2321fdfcbda02d8099a5c71a510719bc4c526c3099b1905d575efc \\
    --hash=sha256:6f0034ee57d02cfdf0712ce402042b55de19acf1c00b506c3a93f1c1f2566cb2 \\
    --hash=sha256:50da30b90c487398df204d3d0ffdcf644e0ce2fca636e2220474986ba70e5ff8 \\
    --hash=sha256:813294317a8b2a3f51d18c403b98a95f61a7c31e930a908a6143e6602a2212cc
"""
_CBC_WINDOWS_VERSION = "2.10.12"
_CBC_WINDOWS_URL = (
    f"https://github.com/coin-or/Cbc/releases/download/releases%2F{_CBC_WINDOWS_VERSION}/"
    f"Cbc-releases.{_CBC_WINDOWS_VERSION}-w64-msvc17-md.zip"
)
_CBC_WINDOWS_SHA256 = "6acf3e300945b815b2cbb2b16d3732eeeec968a4962249167827062bbf83b3a3"
_GLPK_WINDOWS_VERSION = "4.65"
_GLPK_WINDOWS_URL = (
    "https://github.com/EAPD-DRB/MUIOGO/releases/download/solver-binaries/"
    f"winglpk-{_GLPK_WINDOWS_VERSION}.zip"
)
# SHA-1 published by SourceForge for winglpk-4.65.zip — used for upstream
# traceability so anyone can verify this is the same file.
_GLPK_WINDOWS_SHA1 = "c232374bd706e39fdbe5cc4a7c38116e819daafa"

# Core packages that must be importable after setup
REQUIRED_IMPORTS = [
    "flask",
    "flask_cors",
    "pandas",
    "numpy",
    "openpyxl",
    "waitress",
    "dotenv",
]

# ──────────────────────────────────────────────────────────────────────────────
# Utilities
# ──────────────────────────────────────────────────────────────────────────────

BOLD = "\033[1m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
RESET = "\033[0m"

# Disable colours when not in a real terminal (CI, pipes, Windows without ANSI)
if not sys.stdout.isatty():
    BOLD = GREEN = YELLOW = RED = RESET = ""


def _print_header(msg: str) -> None:
    print(f"\n{BOLD}{'=' * 60}")
    print(f"  {msg}")
    print(f"{'=' * 60}{RESET}\n")


def _print_pass(label: str, detail: str = "") -> None:
    suffix = f"  ({detail})" if detail else ""
    print(f"  {GREEN}[PASS]{RESET} {label}{suffix}")


def _print_fail(label: str, detail: str = "") -> None:
    suffix = f"  ({detail})" if detail else ""
    print(f"  {RED}[FAIL]{RESET} {label}{suffix}")


def _print_warn(label: str, detail: str = "") -> None:
    suffix = f"  ({detail})" if detail else ""
    print(f"  {YELLOW}[WARN]{RESET} {label}{suffix}")


def _print_skipped(label: str, detail: str = "") -> None:
    suffix = f"  ({detail})" if detail else ""
    print(f"  {YELLOW}[SKIPPED]{RESET} {label}{suffix}")


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Run a command, printing it first, and return the result."""
    print(f"  $ {' '.join(cmd)}")
    return subprocess.run(cmd, **kwargs)


def _which(name: str) -> str | None:
    """Cross-platform shutil.which wrapper."""
    return shutil.which(name)


def _python_supported(version: tuple[int, int]) -> bool:
    return MIN_PYTHON <= version < MAX_PYTHON


def _requirements_hash_file() -> Path:
    return VENV_DIR / ".requirements.sha256"


def _read_env_lines() -> list[str] | None:
    if not ENV_FILE.exists():
        return []
    try:
        return ENV_FILE.read_text(encoding="utf-8").splitlines()
    except Exception:
        return None


def _read_env_var(name: str) -> str | None:
    lines = _read_env_lines()
    if lines is None:
        return None

    prefix = f"{name}="
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or not line.startswith(prefix):
            continue

        value = line.split("=", 1)[1].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        return value or None

    return None


def _format_env_value(value: str) -> str:
    if value and not any(ch in value for ch in " \t#'\""):
        return value
    return "'" + value.replace("'", "\\'") + "'"


def _upsert_env_var(name: str, value: str) -> bool:
    lines = _read_env_lines()
    if lines is None:
        return False

    new_entry = f"{name}={_format_env_value(value)}"
    prefix = f"{name}="

    for i, raw_line in enumerate(lines):
        if raw_line.strip().startswith(prefix):
            lines[i] = new_entry
            break
    else:
        if lines and lines[-1] != "":
            lines.append("")
        lines.append(new_entry)

    try:
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        return False

    if SYSTEM != "Windows":
        try:
            os.chmod(ENV_FILE, 0o600)
        except OSError:
            pass

    return True


def _configured_env_var(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    if not value:
        value = _read_env_var(name) or ""
    value = value.strip().strip("\"'")
    return value or None


def _solver_binary_names(binary_name: str) -> list[str]:
    names = [binary_name]
    if SYSTEM == "Windows" and not binary_name.lower().endswith(".exe"):
        names.insert(0, f"{binary_name}.exe")
    return names


def _find_solver_binary(path: Path, binary_name: str) -> Path | None:
    binary_names = _solver_binary_names(binary_name)

    if path.is_file():
        lowered_names = {name.lower() for name in binary_names}
        return path if path.name.lower() in lowered_names else None

    if not path.is_dir():
        return None

    for name in binary_names:
        candidate = path / name
        if candidate.is_file():
            return candidate

    return None


def _find_solver_binary_on_path(binary_name: str) -> Path | None:
    for solver_name in _solver_binary_names(binary_name):
        which = _which(solver_name)
        if which:
            return Path(which).resolve()

    return None


def _validate_configured_solver_binary(binary_name: str, env_var: str) -> Path | None:
    env_val = _configured_env_var(env_var)
    if not env_val:
        return None

    env_path = Path(env_val).expanduser()
    env_binary = _find_solver_binary(env_path, binary_name)
    if env_binary is not None:
        return env_binary.resolve()

    raise RuntimeError(
        f"{env_var} is set to '{env_val}', but no '{binary_name}' binary was found there. "
        f"Set {env_var} to the solver executable or to the directory containing it."
    )


def _resolve_solver_binary(binary_name: str, env_var: str) -> Path | None:
    env_val = _configured_env_var(env_var)
    if env_val:
        env_path = Path(env_val).expanduser()
        env_binary = _find_solver_binary(env_path, binary_name)
        if env_binary is not None:
            return env_binary.resolve()

    return _find_solver_binary_on_path(binary_name)


def _persist_solver_env_path(env_var: str, bin_dir: Path) -> None:
    bin_dir_str = str(bin_dir)
    os.environ[env_var] = bin_dir_str

    if _upsert_env_var(env_var, bin_dir_str):
        _print_pass(f"Persisted {env_var}", str(ENV_FILE))
    else:
        _print_warn(
            f"Could not persist {env_var} to .env",
            "Solver may only be available in new terminals via PATH.",
        )


def _ensure_secret_key_in_env() -> bool:
    """Create a persistent MUIOGO secret key in .env if one does not exist."""
    _print_header("Step 2a: App secret key")

    lines: list[str] = []
    if ENV_FILE.exists():
        try:
            lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
        except Exception as exc:
            _print_fail("Could not read .env file", str(exc))
            return False

    key_line_index: int | None = None
    for i, raw_line in enumerate(lines):
        line = raw_line.strip()
        if line.startswith("MUIOGO_SECRET_KEY="):
            value = line.split("=", 1)[1].strip()
            if value:
                _print_pass("MUIOGO_SECRET_KEY already configured", str(ENV_FILE))
                return True
            key_line_index = i  # empty value — will replace below

    existing_key = os.environ.get("MUIOGO_SECRET_KEY", "").strip()
    new_key = existing_key or secrets.token_hex(32)
    new_entry = f"MUIOGO_SECRET_KEY={new_key}"

    if key_line_index is not None:
        lines[key_line_index] = new_entry
    else:
        if lines and lines[-1] != "":
            lines.append("")
        lines.append(new_entry)

    try:
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception as exc:
        _print_fail("Could not write .env file", str(exc))
        return False

    if SYSTEM != "Windows":
        try:
            os.chmod(ENV_FILE, 0o600)
        except OSError:
            pass  # best-effort

    if existing_key:
        _print_pass("Persisted existing MUIOGO_SECRET_KEY to .env", str(ENV_FILE))
    else:
        _print_pass("Created persistent MUIOGO_SECRET_KEY", str(ENV_FILE))
    return True


def _resolve_venv_dir(venv_dir_arg: str | None) -> Path:
    if venv_dir_arg:
        return Path(venv_dir_arg).expanduser().resolve()

    env_override = os.environ.get("MUIOGO_VENV_DIR", "").strip()
    if env_override:
        return Path(env_override).expanduser().resolve()

    # Project-local .venv, matching the uv installer and the start/smoke scripts.
    return (PROJECT_ROOT / ".venv").resolve()


def _sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _sha1(path: Path) -> str:
    hasher = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _read_requirements_hash() -> str | None:
    hash_file = _requirements_hash_file()
    if not hash_file.exists():
        return None
    try:
        return hash_file.read_text(encoding="utf-8").strip() or None
    except Exception:
        return None


def _read_demo_marker() -> dict | None:
    if not DEMO_DATA_MARKER.exists():
        return None
    try:
        return json.loads(DEMO_DATA_MARKER.read_text(encoding="utf-8"))
    except Exception:
        return None


def demo_data_present() -> bool:
    """Fast presence check only: marker + required directory existence."""
    if _read_demo_marker() is None:
        return False
    return all(path.exists() and path.is_dir() for path in DEMO_DATA_REQUIRED_DIRS)


def _confirm_force_demo_data(force: bool, yes: bool) -> bool:
    if not force:
        return True
    if yes:
        return True
    if not sys.stdin.isatty():
        _print_fail(
            "Refusing forced demo-data reinstall in non-interactive mode",
            "Re-run with --force-demo-data --yes to confirm.",
        )
        return False
    print()
    print("  [WARN] --force-demo-data will remove existing demo-data folders before reinstall.")
    answer = input("  Type REINSTALL to continue: ").strip()
    if answer != "REINSTALL":
        _print_warn("Demo-data reinstall cancelled by user")
        return False
    return True


def _safe_extract_zip(zf: zipfile.ZipFile, target_dir: Path) -> None:
    target_root = target_dir.resolve()
    for member in zf.infolist():
        member_path = target_root / member.filename
        resolved = member_path.resolve()
        if not str(resolved).startswith(str(target_root)):
            raise RuntimeError(f"Unsafe zip entry path: {member.filename}")
    zf.extractall(target_root)


def _demo_data_paths_to_remove() -> list[Path]:
    marker = _read_demo_marker() or {}
    paths: list[Path] = []
    marker_paths = marker.get("installed_paths", [])
    for rel in marker_paths:
        p = (PROJECT_ROOT / rel).resolve()
        if str(p).startswith(str(DATA_STORAGE_DIR.resolve())):
            paths.append(p)
    for p in DEMO_DATA_REQUIRED_DIRS:
        if p not in paths:
            paths.append(p)
    return paths


def install_demo_data(force: bool, yes: bool) -> bool:
    _print_header("Step 4: Demo data")

    if not _confirm_force_demo_data(force=force, yes=yes):
        return False

    if demo_data_present() and not force:
        _print_pass("Demo data already installed", str(DEMO_DATA_REQUIRED_DIRS[0]))
        return True

    # Self-heal a stale cache: if the cached archive exists but no longer matches
    # the pinned hash (e.g. the release asset was recompressed/updated), drop it so
    # the download path below re-fetches the current one. Without this a stale
    # assets/demo-data/CLEWs.Demo.zip makes the checksum verification further down
    # fail hard instead of recovering -- notably on --force-demo-data, which clears
    # the extracted dirs but not the cached archive.
    if DEMO_DATA_ARCHIVE.exists() and _sha256(DEMO_DATA_ARCHIVE) != DEMO_DATA_ARCHIVE_SHA256:
        print("  Cached demo-data archive is stale (hash mismatch); re-downloading ...")
        DEMO_DATA_ARCHIVE.unlink()

    if not DEMO_DATA_ARCHIVE.exists():
        print("  Demo-data archive not found locally; downloading from release asset ...")
        DEMO_DATA_ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            fd, tmp_str = tempfile.mkstemp(suffix=".zip")
            os.close(fd)
            tmp_path = Path(tmp_str)
            req = urllib.request.Request(
                DEMO_DATA_ARCHIVE_URL, headers={"User-Agent": "Mozilla/5.0"}
            )
            with urllib.request.urlopen(req, timeout=120) as response:
                with open(tmp_path, "wb") as f:
                    f.write(response.read())
            dl_sha = _sha256(tmp_path)
            if dl_sha != DEMO_DATA_ARCHIVE_SHA256:
                _print_fail(
                    "Demo-data download checksum mismatch",
                    f"expected {DEMO_DATA_ARCHIVE_SHA256}, got {dl_sha}",
                )
                return False
            shutil.move(str(tmp_path), str(DEMO_DATA_ARCHIVE))
            _print_pass("Demo-data archive downloaded", str(DEMO_DATA_ARCHIVE))
        except Exception as exc:
            _print_fail("Failed to download demo-data archive", str(exc))
            return False
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    if force:
        targets = [p for p in _demo_data_paths_to_remove() if p.exists()]
        if targets:
            print("  Removing existing demo-data targets:")
            for target in targets:
                print(f"    - {target}")
        for target in targets:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        if DEMO_DATA_MARKER.exists():
            DEMO_DATA_MARKER.unlink()

    print("  Verifying demo-data archive checksum ...")
    current_sha = _sha256(DEMO_DATA_ARCHIVE)
    if current_sha != DEMO_DATA_ARCHIVE_SHA256:
        _print_fail(
            "Demo-data checksum mismatch",
            f"expected {DEMO_DATA_ARCHIVE_SHA256}, got {current_sha}",
        )
        return False
    _print_pass("Demo-data archive checksum", current_sha)

    print("  Extracting demo data archive ...")
    try:
        with zipfile.ZipFile(DEMO_DATA_ARCHIVE, "r") as zf:
            _safe_extract_zip(zf, PROJECT_ROOT)
    except Exception as exc:
        _print_fail("Failed to extract demo-data archive", str(exc))
        return False

    if not all(path.exists() and path.is_dir() for path in DEMO_DATA_REQUIRED_DIRS):
        missing = [str(path) for path in DEMO_DATA_REQUIRED_DIRS if not path.exists()]
        _print_fail("Demo data extraction incomplete", ", ".join(missing))
        return False

    marker_data = {
        "archive": str(DEMO_DATA_ARCHIVE.relative_to(PROJECT_ROOT)),
        "archive_sha256": DEMO_DATA_ARCHIVE_SHA256,
        "installed_paths": [str(path.relative_to(PROJECT_ROOT)) for path in DEMO_DATA_REQUIRED_DIRS],
    }
    DEMO_DATA_MARKER.write_text(json.dumps(marker_data, indent=2), encoding="utf-8")
    _print_pass("Demo data installed", str(DEMO_DATA_REQUIRED_DIRS[0]))
    return True


def check_demo_data() -> bool:
    _print_header("Step 4: Demo data (check)")
    if demo_data_present():
        _print_pass("Demo data present", str(DEMO_DATA_REQUIRED_DIRS[0]))
        return True
    _print_fail(
        "Demo data not found",
        "Run setup (default installs demo data), or use --force-demo-data --yes to reinstall.",
    )
    return False


def _is_admin() -> bool:
    if SYSTEM != "Windows":
        return True
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def _windows_add_to_user_path(bin_dir: Path) -> None:
    """Mutate current-session PATH, persist to HKCU registry, and broadcast change."""
    # Mutate PATH in current session so verification passes immediately
    current = os.environ.get("PATH", "")
    entries = current.split(os.pathsep)
    bin_str = str(bin_dir)

    entries_lower = [e.lower() for e in entries]
    if bin_str.lower() not in entries_lower:
        os.environ["PATH"] = bin_str + os.pathsep + current

    # Persist to user PATH via registry
    try:
        import winreg
        import ctypes
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            "Environment",
            0,
            winreg.KEY_READ | winreg.KEY_SET_VALUE,
        ) as key:
            try:
                cur, _ = winreg.QueryValueEx(key, "PATH")
            except FileNotFoundError:
                cur = ""

            existing_paths_lower = [p.strip().lower() for p in cur.split(";") if p.strip()]

            if bin_str.lower() not in existing_paths_lower:
                new_path = f"{bin_str};{cur}" if cur else bin_str
                winreg.SetValueEx(
                    key,
                    "PATH",
                    0,
                    winreg.REG_EXPAND_SZ,
                    new_path,
                )
        # Broadcast PATH change
        ctypes.windll.user32.SendMessageTimeoutW(
            0xFFFF, 0x001A, 0, "Environment", 0, 1000, None
        )
    except Exception as exc:
        _print_warn(
            "Could not persist solver to user PATH; add manually", f"{bin_dir} ({exc})"
        )
    print("  Note: open a NEW terminal for this PATH change to take effect.")


def _install_cbc_windows_manual() -> bool:
    """
    Download the official CBC Windows binary, verify its SHA-256 checksum,
    extract to %LOCALAPPDATA%\\cbc, and add the bin directory to the user PATH.
    """
    install_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "cbc"
    tmp_path: Path | None = None

    try:
        _print_warn("Attempting manual CBC installation...")
        install_dir.mkdir(parents=True, exist_ok=True)

        fd, tmp_str = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        tmp_path = Path(tmp_str)

        print(f"  Downloading CBC {_CBC_WINDOWS_VERSION} from GitHub ...")
        req = urllib.request.Request(_CBC_WINDOWS_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as response:
            with open(tmp_path, "wb") as f:
                f.write(response.read())

        print("  Verifying CBC archive checksum ...")
        actual_sha = _sha256(tmp_path)
        if actual_sha.lower() != _CBC_WINDOWS_SHA256.lower():
            _print_fail(
                "CBC download checksum mismatch — aborting installation",
                f"expected {_CBC_WINDOWS_SHA256}, got {actual_sha}",
            )
            return False
        _print_pass("CBC archive checksum verified", actual_sha)

        print("  Extracting CBC ...")
        with zipfile.ZipFile(tmp_path, "r") as zf:
            _safe_extract_zip(zf, install_dir)

        bin_dir = install_dir / f"Cbc-releases.{_CBC_WINDOWS_VERSION}-w64-msvc17-md" / "bin"
        if not bin_dir.exists():
            # Fallback: search extracted tree for cbc.exe
            matches = list(install_dir.rglob("cbc.exe"))
            if not matches:
                _print_fail("cbc.exe not found in extracted archive")
                return False
            bin_dir = matches[0].parent

        _windows_add_to_user_path(bin_dir)
        _persist_solver_env_path("SOLVER_CBC_PATH", bin_dir)
        _print_pass("CBC installed", str(bin_dir))
        return True

    except Exception as exc:
        _print_fail("CBC manual install failed", str(exc))
        return False

    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _install_glpk_windows_manual() -> bool:
    """
    Fallback: download the original winglpk-4.65.zip (mirrored on the
    project's GitHub releases), verify against SourceForge's published
    SHA-1 checksum, extract, and add to PATH.

    This is only used when Chocolatey is unavailable or
    ``choco install glpk`` fails.
    """
    install_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "glpk"
    tmp_path: Path | None = None

    try:
        _print_warn("Attempting manual GLPK installation...")
        install_dir.mkdir(parents=True, exist_ok=True)

        fd, tmp_str = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        tmp_path = Path(tmp_str)

        print(f"  Downloading GLPK {_GLPK_WINDOWS_VERSION} from GitHub ...")
        req = urllib.request.Request(_GLPK_WINDOWS_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as response:
            with open(tmp_path, "wb") as f:
                f.write(response.read())

        print("  Verifying GLPK archive checksum ...")
        actual_sha = _sha1(tmp_path)
        if actual_sha.lower() != _GLPK_WINDOWS_SHA1.lower():
            _print_fail(
                "GLPK download checksum mismatch — aborting installation",
                f"expected {_GLPK_WINDOWS_SHA1}, got {actual_sha}",
            )
            return False
        _print_pass("GLPK archive checksum verified", actual_sha)

        print("  Extracting GLPK ...")
        with zipfile.ZipFile(tmp_path, "r") as zf:
            _safe_extract_zip(zf, install_dir)

        extract_root = install_dir / f"glpk-{_GLPK_WINDOWS_VERSION}"
        machine = platform.machine().lower()

        # Windows ARM64 uses the x64 GLPK build via emulation.
        preferred_subdirs = (
            ["w64", "w32"]
            if machine in {"amd64", "x86_64", "arm64", "aarch64"}
            else ["w32", "w64"]
        )

        bin_dir: Path | None = None
        for subdir in preferred_subdirs:
            candidate = extract_root / subdir / "glpsol.exe"
            if candidate.is_file():
                bin_dir = candidate.parent
                break

        if bin_dir is None:
            _print_fail("glpsol.exe not found in extracted archive")
            return False

        _windows_add_to_user_path(bin_dir)
        _persist_solver_env_path("SOLVER_GLPK_PATH", bin_dir)
        _print_pass("GLPK installed", str(bin_dir))
        return True

    except Exception as exc:
        _print_fail("GLPK manual install failed", str(exc))
        return False

    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


# ──────────────────────────────────────────────────────────────────────────────
# Step 1 – Python virtual environment
# ──────────────────────────────────────────────────────────────────────────────

def _venv_python() -> Path:
    """Return the path to the venv Python interpreter."""
    if SYSTEM == "Windows":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def setup_venv() -> bool:
    """Create a Python venv if one does not already exist."""
    _print_header("Step 1: Python virtual environment")

    try:
        VENV_DIR.parent.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        _print_fail("Could not create parent directory for venv", str(exc))
        return False

    if _venv_python().exists():
        print(f"  Virtual environment already exists at {VENV_DIR}")
        return True

    print(f"  Creating virtual environment at {VENV_DIR} ...")
    try:
        venv.create(str(VENV_DIR), with_pip=True)
        print(f"  {GREEN}Virtual environment created.{RESET}")
        return True
    except Exception as exc:
        _print_fail("Could not create venv", str(exc))
        return False


# ──────────────────────────────────────────────────────────────────────────────
# Step 2 – Python dependencies
# ──────────────────────────────────────────────────────────────────────────────

def install_python_deps() -> bool:
    """Install Python dependencies from requirements.txt into the venv."""
    _print_header("Step 2: Python dependencies")

    if not REQUIREMENTS.exists():
        _print_fail("requirements.txt not found", str(REQUIREMENTS))
        return False

    python = str(_venv_python())
    current_req_hash = _sha256(REQUIREMENTS)
    cached_req_hash = _read_requirements_hash()

    if cached_req_hash == current_req_hash:
        # Guard against stale cache file if environment is partially broken.
        sanity = subprocess.run(
            [python, "-c", "import flask"],
            capture_output=True,
            text=True,
        )
        if sanity.returncode == 0:
            _print_pass("Python dependencies already up to date", "requirements hash unchanged")
            return True
        _print_warn(
            "Dependency cache invalid",
            "requirements unchanged but import sanity check failed; reinstalling",
        )

    # Upgrade pip first
    _run([python, "-m", "pip", "install", "--upgrade", "pip"],
         capture_output=True)

    result = _run(
        [python, "-m", "pip", "install", "-r", str(REQUIREMENTS)],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        _print_fail("pip install failed")
        print(result.stderr[-2000:] if result.stderr else "(no stderr)")
        return False

    try:
        _requirements_hash_file().write_text(current_req_hash + "\n", encoding="utf-8")
    except Exception as exc:
        _print_warn("Could not write requirements cache file", str(exc))

    print(f"  {GREEN}Python dependencies installed.{RESET}")
    return True


# ──────────────────────────────────────────────────────────────────────────────
# Step 3 – Solver dependencies (GLPK & CBC)
# ──────────────────────────────────────────────────────────────────────────────

def _get_cbc(tmp: Path) -> Path:
    """Download CBC for this computer; returns the folder that holds its bin and lib."""
    computer = (SYSTEM, platform.machine())
    if computer not in _CBC_BUILDS:
        raise RuntimeError(f"the CBC project has no ready-made program for {' '.join(computer)}")
    build, checksum = _CBC_BUILDS[computer]
    archive = tmp / "cbc.tar.gz"
    req = urllib.request.Request(_CBC_URL.format(build=build), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as response, open(archive, "wb") as f:
        shutil.copyfileobj(response, f)
    if (actual := _sha256(archive)) != checksum:
        raise RuntimeError(f"checksum mismatch: expected {checksum}, got {actual}")
    with tarfile.open(archive) as tar:
        tar.extractall(tmp / "cbc", filter="data")
    return next((tmp / "cbc").rglob("bin/cbc")).parent.parent


def _library_beside(program: bytes, system: str) -> bytes:
    """The GLPK program looks for its library in the folder where it was built, on somebody
    else's computer. Point it to the lib folder beside it. The text keeps its length, so
    nothing else in the file moves."""
    beside = b"@loader_path/../lib" if system == "Darwin" else b"$ORIGIN/../lib"
    return re.sub(
        rb"/[^\0]*/cmeel\.prefix/lib(/[^\0]+)?",
        lambda found: (beside + (found[1] or b"")).ljust(len(found[0]), b"\0"),
        program,
    )


def _get_glpk(tmp: Path) -> Path:
    """Download GLPK for this computer; returns the folder that holds its bin and lib."""
    venv.create(tmp / "venv", with_pip=True, symlinks=True)     # a copy of uv's Python does not start
    (tmp / "glpk.txt").write_text(_GLPK_REQUIREMENT, encoding="utf-8")
    pip = subprocess.run(
        [str(tmp / "venv" / "bin" / "python"), "-m", "pip", "install", "--quiet", "--no-deps",
         "--only-binary", ":all:", "--require-hashes", "-r", str(tmp / "glpk.txt")],
        capture_output=True, text=True,
    )
    if pip.returncode != 0:
        raise RuntimeError((pip.stderr.strip().splitlines() or ["pip install failed"])[-1])
    folder = next((tmp / "venv").rglob("cmeel.prefix"))
    program = folder / "bin" / "glpsol"
    program.write_bytes(_library_beside(program.read_bytes(), SYSTEM))
    if SYSTEM == "Darwin":      # macOS starts a changed program only when it is signed again
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(program)],
                       capture_output=True, check=True)
    return folder


def _starts(program: Path) -> bool:
    try:
        answer = subprocess.run([str(program), "--version" if program.name == "glpsol" else "-stop"],
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return answer.returncode == 0


def _use_ready_made(name: str, env_var: str) -> bool:
    """Start the solver in SOLVERS_DIR once; when it answers, MUIOGO uses it from now on."""
    bin_dir = SOLVERS_DIR / ("glpk" if name == "glpsol" else name) / "bin"
    if not _starts(bin_dir / name):
        return False
    _persist_solver_env_path(env_var, bin_dir)
    return True


def _install_ready_made(name: str, env_var: str, get) -> None:
    """Put a ready-made solver in SOLVERS_DIR: nothing to compile and no password.

    A problem is a warning, not an error: MUIOGO runs without a solver, and the end of
    the setup says how to install the one that is missing.
    """
    if _use_ready_made(name, env_var):      # another MUIOGO of this user put it there
        return
    print(f"  Downloading {name} ...")
    try:
        with tempfile.TemporaryDirectory(prefix="muiogo-solver-") as tmp:
            shutil.copytree(get(Path(tmp)), SOLVERS_DIR / ("glpk" if name == "glpsol" else name),
                            dirs_exist_ok=True)
    except Exception as exc:
        _print_warn(f"Could not install {name}", str(exc))
        return
    if not _use_ready_made(name, env_var):
        _print_warn(f"The ready-made {name} does not start on this computer")


def install_solvers() -> bool:
    """Install the solvers (GLPK and CBC) that this computer does not have yet."""
    _print_header("Step 3: Solver dependencies (GLPK & CBC)")

    glpk_ok = _resolve_solver_binary("glpsol", "SOLVER_GLPK_PATH") is not None
    cbc_ok = _resolve_solver_binary("cbc", "SOLVER_CBC_PATH") is not None

    if SYSTEM != "Windows":     # a damaged solver counts as missing, so running the setup again replaces it
        glpk_ok = glpk_ok and _starts(_resolve_solver_binary("glpsol", "SOLVER_GLPK_PATH"))
        cbc_ok = cbc_ok and _starts(_resolve_solver_binary("cbc", "SOLVER_CBC_PATH"))

    if glpk_ok and cbc_ok:
        _print_pass("  Both solvers are already available — skipping.")
        return True

    success = True

    # ── macOS and Linux ───────────────────────────────────────────────────
    if SYSTEM in ("Darwin", "Linux"):
        if not glpk_ok:
            _install_ready_made("glpsol", "SOLVER_GLPK_PATH", _get_glpk)
        if not cbc_ok:
            _install_ready_made("cbc", "SOLVER_CBC_PATH", _get_cbc)

    # ── Windows ───────────────────────────────────────────────────────────
    elif SYSTEM == "Windows":
        if _which("choco"):
            if not _is_admin():
                _print_warn(
                    "Not running as Administrator",
                    "choco installs may fail; solvers will use manual fallback if needed.",
                )

            if not glpk_ok:
                r = _run(["choco", "install", "glpk", "-y"],
                         capture_output=True, text=True)
                if r.returncode != 0:
                    _print_warn("choco install glpk failed, using manual fallback")
                    if not _install_glpk_windows_manual():
                        success = False

            if not cbc_ok:
                r = _run(["choco", "install", "coinor-cbc", "-y"],
                         capture_output=True, text=True)
                if r.returncode != 0:
                    _print_warn("coinor-cbc not available via Chocolatey, using manual fallback")
                    if not _install_cbc_windows_manual():
                        success = False

        elif _which("winget"):
            _print_warn("winget detected but GLPK/CBC not available via winget.")

            if not glpk_ok:
                if not _install_glpk_windows_manual():
                    success = False

            if not cbc_ok:
                if not _install_cbc_windows_manual():
                    success = False

        else:
            _print_warn("No supported package manager (choco/winget) found on Windows.")

            if not glpk_ok:
                if not _install_glpk_windows_manual():
                    success = False

            if not cbc_ok:
                if not _install_cbc_windows_manual():
                    success = False

    # ── Report per-solver status ─────────────────────────────────────────
    glpk_exec = _resolve_solver_binary("glpsol", "SOLVER_GLPK_PATH")
    cbc_exec = _resolve_solver_binary("cbc", "SOLVER_CBC_PATH")

    if glpk_exec is not None:
        _print_pass("GLPK (glpsol) available", str(glpk_exec.parent))
    else:
        _print_warn("GLPK (glpsol) not installed", "needed only to solve models")

    if cbc_exec is not None:
        _print_pass("CBC available", str(cbc_exec.parent))
    else:
        _print_warn("CBC not installed", "needed only to solve models")

    if glpk_exec is not None and cbc_exec is not None:
        print(f"\n  {GREEN}Solver dependencies installed.{RESET}")
    # Manual steps for a still-missing solver are printed at the END of the run
    # (by _print_summary) so they're the last thing the user sees, not buried in
    # the middle of Step 3.

    return success


def _print_solver_manual_instructions() -> None:
    """Print targeted manual installation instructions for missing solvers."""
    glpk_missing = _resolve_solver_binary("glpsol", "SOLVER_GLPK_PATH") is None
    cbc_missing = _resolve_solver_binary("cbc", "SOLVER_CBC_PATH") is None

    if not glpk_missing and not cbc_missing:
        return

    print(f"\n  {YELLOW}Manual solver installation:{RESET}\n")

    if SYSTEM == "Windows":
        print("  The easiest way to install solvers on Windows is via Chocolatey.")
        print("  Install Chocolatey: https://chocolatey.org/install")
        print()
        if glpk_missing:
            print("  GLPK:")
            print("    choco install glpk")
            print("    or download from https://sourceforge.net/projects/winglpk/")
            print()
        if cbc_missing:
            print("  CBC (COIN-OR):")
            print("    choco install coinor-cbc")
            print("    or download from https://github.com/coin-or/Cbc/releases")
            print()
    elif SYSTEM == "Darwin":
        missing = [name for name, gone in (("glpk", glpk_missing), ("cbc", cbc_missing)) if gone]
        print("  Run this setup again. If it still fails, install Homebrew (https://brew.sh) and run:")
        print(f"    brew install {' '.join(missing)}")
        print()
    else:
        if glpk_missing:
            print("  GLPK:")
            print("    Ubuntu:  sudo apt-get install -y glpk-utils")
            print("    Fedora:  sudo dnf install -y glpk-utils")
            print("    Arch:    sudo pacman -S glpk")
            print()
        if cbc_missing:
            print("  CBC (COIN-OR):")
            print("    Ubuntu:  sudo apt-get install -y coinor-cbc")
            print("    Fedora:  sudo dnf install -y coin-or-Cbc")
            print("    Arch:    sudo pacman -S coin-or-cbc")
            print()


# ──────────────────────────────────────────────────────────────────────────────
# Step 5 – Post-setup verification
# ──────────────────────────────────────────────────────────────────────────────

def run_checks() -> bool:
    """Run all verification checks and return True if everything passes."""
    _print_header("Step 5: Verification checks")

    all_ok = True
    venv_python = _venv_python()
    python = str(venv_python)

    # 4a – venv Python exists
    if venv_python.exists():
        _print_pass("Python venv exists", str(venv_python))
    else:
        _print_fail("Python venv not found", str(venv_python))
        all_ok = False

    # 4b – Key Python packages importable
    print()
    print("  Checking Python imports:")
    if venv_python.exists():
        for pkg in REQUIRED_IMPORTS:
            result = subprocess.run(
                [python, "-c", f"import {pkg}"],
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                _print_pass(f"import {pkg}")
            else:
                _print_fail(f"import {pkg}", result.stderr.strip().split("\n")[-1])
                all_ok = False
    else:
        _print_warn("Skipping import checks", "venv is missing; run full setup first")

    # 4c – Solver binaries
    print()
    print("  Checking solver binaries:")

    # GLPK: glpsol --version works normally
    try:
        glpsol_exec = _validate_configured_solver_binary("glpsol", "SOLVER_GLPK_PATH")
    except RuntimeError as exc:
        _print_fail("GLPK (glpsol)", str(exc))
        all_ok = False
    else:
        if glpsol_exec is None:
            glpsol_exec = _find_solver_binary_on_path("glpsol")

        if glpsol_exec is None:
            _print_warn("GLPK (glpsol) not installed", "needed only to solve models")
        else:
            try:
                r = subprocess.run(
                    [str(glpsol_exec), "--version"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                version_line = (r.stdout or r.stderr or "").strip().split("\n")[0]
                if r.returncode == 0:
                    _print_pass("GLPK (glpsol)", version_line)
                else:
                    _print_fail("GLPK (glpsol)", f"exit={r.returncode}; {version_line}")
                    all_ok = False
            except subprocess.TimeoutExpired:
                _print_fail("GLPK (glpsol)", "timed out while checking solver")
                all_ok = False

    # CBC: probe with -stop for a non-interactive check.
    try:
        cbc_exec = _validate_configured_solver_binary("cbc", "SOLVER_CBC_PATH")
    except RuntimeError as exc:
        _print_fail("CBC", str(exc))
        all_ok = False
    else:
        if cbc_exec is None:
            cbc_exec = _find_solver_binary_on_path("cbc")

        if cbc_exec is None:
            _print_warn("CBC not installed", "needed only to solve models")
        else:
            try:
                r = subprocess.run(
                    [str(cbc_exec), "-stop"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                output = (r.stdout or r.stderr or "").strip()
                lines = [line.strip() for line in output.splitlines() if line.strip()]
                version_info = lines[1] if len(lines) > 1 else (lines[0] if lines else "cbc responded")
                if r.returncode == 0:
                    _print_pass("CBC", version_info)
                else:
                    _print_fail("CBC", f"exit={r.returncode}; {version_info}")
                    all_ok = False
            except subprocess.TimeoutExpired:
                _print_fail("CBC", "timed out while checking solver")
                all_ok = False

    # 4d – Basic app startup check (import the Flask app module)
    print()
    print("  Checking app startup:")
    if venv_python.exists():
        startup_check = subprocess.run(
            [
                python, "-c",
                (
                    "import sys; "
                    f"sys.path.insert(0, {str(PROJECT_ROOT / 'API')!r}); "
                    "import app as muiogo_app; "
                    "assert hasattr(muiogo_app, 'app'); "
                    "print('API app module loadable')"
                ),
            ],
            capture_output=True,
            text=True,
            cwd=str(PROJECT_ROOT),
        )
        if startup_check.returncode == 0:
            _print_pass("Flask app module loads without error")
        else:
            err = startup_check.stderr.strip().split("\n")[-1] if startup_check.stderr else "unknown"
            _print_fail("Flask app module failed to load", err)
            all_ok = False
    else:
        _print_warn("Skipping app startup check", "venv is missing; run full setup first")

    return all_ok


# ──────────────────────────────────────────────────────────────────────────────
# Summary and next steps
# ──────────────────────────────────────────────────────────────────────────────

def _print_summary(results: dict[str, tuple[bool, str]]) -> None:
    """Print a final summary table and actionable next steps."""
    _print_header("Setup Summary")

    all_ok = all(passed for passed, _ in results.values())
    has_warning = any(
        detail.lower().startswith("warning") for _, detail in results.values()
    )

    for step, (passed, detail) in results.items():
        if detail.lower().startswith("skipped"):
            _print_skipped(step, detail)
        elif detail.lower().startswith("warning"):
            _print_warn(step, detail.split(":", 1)[1].strip() if ":" in detail else detail)
        elif passed:
            _print_pass(step, detail)
        else:
            _print_fail(step, detail)

    print()

    if all_ok and not has_warning:
        print(textwrap.dedent(f"""\
        {GREEN}{BOLD}All checks passed! Your MUIOGO environment is ready.{RESET}
        """))
    elif all_ok:
        print(textwrap.dedent(f"""\
        {GREEN}{BOLD}MUIOGO is set up.{RESET} {YELLOW}Some optional components are missing (see warnings above).{RESET}
        """))
    else:
        check_cmd = r'scripts\setup.bat --check' if SYSTEM == "Windows" else "./scripts/setup.sh --check"
        setup_cmd = r'scripts\setup.bat' if SYSTEM == "Windows" else "./scripts/setup.sh"
        print(textwrap.dedent(f"""\
        {RED}{BOLD}Some checks failed.{RESET}

        Next steps:
          - Review the [FAIL] items above.
          - Fix the issues and re-run:
               {check_cmd}
          - If solver install failed, see the manual steps below or run:
               {setup_cmd}
            after installing the solvers manually.
          - For help, see CONTRIBUTING.md or open an issue.
        """))

    # Manual steps for any still-missing solver are printed last (after the
    # summary table) so they're the final thing on screen. No-op on a clean
    # install -- the helper early-returns when nothing is missing.
    _print_solver_manual_instructions()


# ──────────────────────────────────────────────────────────────────────────────
# Main entry point
# ──────────────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="MUIOGO cross-platform development environment setup",
    )
    parser.add_argument(
        "--venv-dir",
        help=(
            "Virtual environment directory path. "
            "Default: <project root>/.venv (or MUIOGO_VENV_DIR if set)."
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run verification checks only (skip install steps)",
    )
    parser.add_argument(
        "--with-demo-data",
        action="store_true",
        dest="with_demo_data",
        help="Install demo data (uses local archive if present, otherwise downloads from release asset). This is the default.",
    )
    parser.add_argument(
        "--no-demo-data",
        action="store_false",
        dest="with_demo_data",
        help="Skip demo-data installation.",
    )
    parser.add_argument(
        "--force-demo-data",
        action="store_true",
        help="Reinstall demo data by deleting existing demo-data targets first.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompts (required for non-interactive force reinstall).",
    )
    parser.add_argument(
        "--platform-only",
        action="store_true",
        help="Skip Python venv/dependency setup and run only platform setup steps after uv sync.",
    )
    parser.set_defaults(with_demo_data=True)
    args = parser.parse_args()

    conda_env = os.environ.get("CONDA_DEFAULT_ENV", "").strip()
    if conda_env:
        print(
            f"{RED}{BOLD}Conda environment is active: {conda_env}{RESET}\n"
            "Run 'conda deactivate' (repeat until no conda env is active), then run setup again."
        )
        return 1

    if args.force_demo_data:
        args.with_demo_data = True

    global VENV_DIR
    VENV_DIR = _resolve_venv_dir(
        venv_dir_arg=args.venv_dir,
    )

    current_py = sys.version_info[:2]
    if not _python_supported(current_py):
        if SYSTEM == "Darwin":
            install_hint = (
                "Install Python 3.11 in Terminal: brew install python@3.11\n"
                "Python.org macOS installer: https://www.python.org/downloads/macos/"
            )
        elif SYSTEM == "Windows":
            install_hint = (
                "Install Python 3.11 in PowerShell: winget install -e --id Python.Python.3.11\n"
                "Python.org Windows installer: https://www.python.org/downloads/windows/"
            )
        else:
            install_hint = (
                "Install Python 3.11 with your package manager.\n"
                "Python.org downloads: https://www.python.org/downloads/"
            )
        print(
            f"{RED}{BOLD}Unsupported Python version: {sys.version.split()[0]}{RESET}\n"
            f"MUIOGO setup currently supports Python >={MIN_PYTHON[0]}.{MIN_PYTHON[1]} "
            f"and <{MAX_PYTHON[0]}.{MAX_PYTHON[1]} (recommended: 3.12).\n"
            f"{install_hint}"
        )
        return 1

    print(f"\n{BOLD}MUIOGO Development Environment Setup{RESET}")
    print(f"  Platform : {SYSTEM} ({platform.machine()})")
    print(f"  Python   : {sys.version.split()[0]}")
    print(f"  Support  : >={MIN_PYTHON[0]}.{MIN_PYTHON[1]}, <{MAX_PYTHON[0]}.{MAX_PYTHON[1]}")
    print(f"  Project  : {PROJECT_ROOT}")
    print(f"  Venv dir : {VENV_DIR}")

    if args.check:
        demo_ok = True
        if args.with_demo_data:
            demo_ok = check_demo_data()
        else:
            _print_header("Step 4: Demo data (check)")
            if demo_data_present():
                _print_warn("Demo data check skipped (--no-demo-data)", "demo data currently present")
            else:
                _print_warn("Demo data check skipped (--no-demo-data)", "demo data not installed")
        check_ok = run_checks()
        return 0 if demo_ok and check_ok else 1

    results: dict[str, tuple[bool, str]] = {}

    if not args.platform_only:
        step1_ok = setup_venv()
        results["Python virtual environment"] = (step1_ok, str(VENV_DIR))

        if step1_ok:
            results["Python dependencies"] = (install_python_deps(), "")
        else:
            results["Python dependencies"] = (False, "skipped because venv setup failed")
            _print_fail("Skipping Python deps (venv setup failed)")
    else:
        _print_header("Step 1 & 2: Skipped (uv-managed environment)")
        _print_pass(
            "Python environment managed by uv",
            "skipping venv creation and pip install",
        )
        results["Python environment"] = (True, "managed by uv sync")

    results["App secret key"] = (_ensure_secret_key_in_env(), str(ENV_FILE))

    solver_ok = install_solvers()
    glpk_present = _resolve_solver_binary("glpsol", "SOLVER_GLPK_PATH") is not None
    cbc_present = _resolve_solver_binary("cbc", "SOLVER_CBC_PATH") is not None
    if not solver_ok:
        solver_detail = "see errors above"
    elif glpk_present and cbc_present:
        solver_detail = "GLPK & CBC installed"
    else:
        missing = " & ".join(
            name for name, present in (("GLPK", glpk_present), ("CBC", cbc_present)) if not present
        )
        solver_detail = f"warning: {missing} not installed; models cannot be solved yet (see the steps below)"
    results["Solver dependencies (GLPK & CBC)"] = (solver_ok, solver_detail)

    demo_detail = ""
    if args.with_demo_data:
        had_demo_before = demo_data_present()
        demo_ok = install_demo_data(
            force=args.force_demo_data,
            yes=args.yes,
        )
        if demo_ok:
            if had_demo_before and not args.force_demo_data:
                demo_detail = "already installed"
            elif args.force_demo_data:
                demo_detail = "reinstalled"
            else:
                demo_detail = "installed"
        else:
            demo_detail = "failed (see logs above)"
        results["Demo data"] = (demo_ok, demo_detail)
    else:
        if demo_data_present():
            demo_detail = "skipped (--no-demo-data); already present"
        else:
            demo_detail = "skipped (--no-demo-data); not installed"
        results["Demo data"] = (True, demo_detail)

    results["Verification checks"] = (run_checks(), "")

    _print_summary(results)

    return 0 if all(passed for passed, _ in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
