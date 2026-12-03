#!/usr/bin/env python3
"""
MUIOGO Cross-Platform Development Setup Script

Sets up a complete development environment for MUIOGO:
  1. Creates or validates a Python virtual environment (venv)
  2. Installs Python dependencies from requirements.txt
  3. Installs solver dependencies (GLPK, CBC) via OS package managers
  4. Installs demo data (downloads from release asset if not cached locally; can be skipped)
  5. Runs post-setup verification checks

Usage:
    python scripts/setup_dev.py          # full setup
    python scripts/setup_dev.py --no-demo-data
    python scripts/setup_dev.py --check  # verification only (skip install)
    python scripts/setup_dev.py --venv-dir ~/my-envs/muiogo
    python scripts/setup_dev.py --force-demo-data --yes

Supports: macOS, Linux (apt/dnf/pacman), Windows

Python support: >=3.11 and <3.13 (recommended: 3.12)

Default venv location: <project root>/.venv (matches the uv installer and start scripts)
"""

import argparse
import hashlib
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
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
# Where a prebuilt CBC (cbcbox) is copied so it survives 'uv sync', which prunes
# anything not in uv.lock from the project .venv. Overridable for tests.
CBC_PREBUILT_DIR = Path.home() / ".local" / "opt" / "cbc"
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

def _detect_linux_pkg_manager() -> tuple[str, list[str], list[str]] | None:
    """
    Detect the Linux package manager and return
    (manager_name, glpk_install_cmd, cbc_install_cmd) or None.
    """
    if _which("apt-get"):
        return (
            "apt",
            ["sudo", "apt-get", "install", "-y", "glpk-utils"],
            ["sudo", "apt-get", "install", "-y", "coinor-cbc"],
        )
    if _which("dnf"):
        return (
            "dnf",
            ["sudo", "dnf", "install", "-y", "glpk-utils"],
            ["sudo", "dnf", "install", "-y", "coin-or-Cbc"],
        )
    if _which("pacman"):
        return (
            "pacman",
            ["sudo", "pacman", "-S", "--noconfirm", "glpk"],
            ["sudo", "pacman", "-S", "--noconfirm", "coin-or-cbc"],
        )
    return None


def _install_homebrew(yes: bool = False) -> tuple[str | None, bool]:
    """Offer to install Homebrew on macOS.

    Returns ``(brew_path, attempted_and_failed)``:
      * ``(path, False)`` — Homebrew is installed and available;
      * ``(None, False)`` — install was declined or skipped (non-fatal);
      * ``(None, True)``  — install was attempted and failed (fatal).

    Homebrew's official installer is interactive — it asks for confirmation and a
    sudo password and may trigger an Xcode Command Line Tools install — so we never
    run it unattended. Under ``--yes`` or a non-interactive shell we point the user
    at https://brew.sh and skip it (a non-fatal decline).
    """
    print(
        "\n  Homebrew is needed to install the GLPK/CBC solvers and is not present."
        "\n  (Homebrew is the standard macOS package manager: https://brew.sh)"
    )

    if yes or not sys.stdin.isatty():
        reason = "--yes given" if yes else "non-interactive shell"
        _print_warn(
            f"Skipping Homebrew install ({reason})",
            "Install it from https://brew.sh, then re-run -- or: brew install glpk cbc",
        )
        return None, False

    try:
        answer = input("  Install Homebrew now? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = "n"  # treat Ctrl+D / Ctrl+C as "decline"
    if answer not in ("y", "yes"):
        _print_warn(
            "Skipping Homebrew install",
            "Install it from https://brew.sh, then re-run -- or: brew install glpk cbc",
        )
        return None, False

    print(
        "  Installing Homebrew via the official installer "
        "(you may be prompted for your password)..."
    )
    installer = (
        '/bin/bash -c "$(curl -fsSL '
        'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
    )
    if subprocess.run(installer, shell=True).returncode != 0:
        _print_fail("Homebrew installation failed", "Install it manually from https://brew.sh")
        return None, True

    # brew is not on this process's PATH yet; add its standard location so the
    # solver install below can find it in the same run.
    for candidate in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
        if Path(candidate).exists():
            os.environ["PATH"] = (
                str(Path(candidate).parent) + os.pathsep + os.environ.get("PATH", "")
            )
            _print_pass("Homebrew installed", candidate)
            return candidate, False

    found = _which("brew")
    if found:
        _print_pass("Homebrew installed", found)
        return found, False
    _print_fail("Homebrew installed but 'brew' not on PATH", "Open a new terminal and re-run.")
    return None, True


def _cbc_bottle_available(brew: str) -> bool:
    """Does Homebrew have a prebuilt CBC bottle for THIS Mac (vs build-from-source)?

    Apple Silicon always has CBC bottles, so we answer True without asking. On Intel
    -- where bottles are rare and brew would otherwise compile for ~6 min -- we ask
    brew for this machine's own bottle tag (codename-free, so it won't go stale on
    new macOS) and check whether cbc ships a bottle for it. If brew can't tell us,
    assume no bottle and let the caller offer the prebuilt cbcbox binary.
    """
    if platform.machine() == "arm64":
        return True
    env = {**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1"}
    try:
        tag = subprocess.run(
            [brew, "ruby", "-e", "puts Utils::Bottles.tag.to_s"],
            capture_output=True, text=True, timeout=30, env=env,
        )
        info = subprocess.run(
            [brew, "info", "--json=v2", "cbc"],
            capture_output=True, text=True, timeout=60, env=env,
        )
        if tag.returncode == 0 and info.returncode == 0 and tag.stdout.strip():
            my_tag = tag.stdout.strip()
            files = json.loads(info.stdout)["formulae"][0]["bottle"]["stable"]["files"]
            return my_tag in files
    except Exception:
        pass
    return False


def _install_prebuilt_cbc() -> None:
    """Install a prebuilt CBC (cbcbox) when Homebrew has no bottle for this Mac.

    Done automatically, like the other solver installs -- it's a fast wheel
    download, no compiling and no sudo, so there's nothing to prompt about. The
    binary plus its bundled libraries is COPIED OUT of a throwaway venv to
    CBC_PREBUILT_DIR and recorded as SOLVER_CBC_PATH; copying out matters because
    'uv sync' prunes anything not in uv.lock from the project .venv. Non-fatal: any
    problem just warns and leaves CBC for the manual steps in the summary.
    """
    print(
        "  No prebuilt CBC via Homebrew for this Mac (brew would compile from"
        "\n  source), so installing a ready-made CBC instead..."
    )
    with tempfile.TemporaryDirectory(prefix="muiogo-cbcbox-") as tmp:
        venv_dir = Path(tmp) / "venv"
        try:
            venv.create(venv_dir, with_pip=True)
        except Exception as exc:
            _print_warn("Could not create a temporary environment for CBC", str(exc))
            return
        tmp_py = venv_dir / "bin" / "python"
        pip_res = subprocess.run(
            [str(tmp_py), "-m", "pip", "install", "--quiet", "cbcbox"],
            capture_output=True, text=True,
        )
        if pip_res.returncode != 0:
            # Most likely no cbcbox wheel for this macOS (the Intel wheel needs
            # macOS 15+). Non-fatal -- fall through to the manual steps.
            _print_warn(
                "Prebuilt CBC isn't available for this macOS",
                "see the CBC steps in the summary (e.g. brew install cbc).",
            )
            return
        locate = subprocess.run(
            [str(tmp_py), "-c", "import cbcbox; print(cbcbox.cbc_bin_path())"],
            capture_output=True, text=True,
        )
        cbc_file = locate.stdout.strip()
        if locate.returncode != 0 or not cbc_file or not Path(cbc_file).is_file():
            _print_warn("Prebuilt CBC install produced no binary",
                        (locate.stderr or "").strip())
            return
        # cbc loads its libraries via @rpath = @loader_path/../lib: it lives at
        # <dist>/bin/cbc and needs <dist>/lib next to it. Copy the WHOLE dist out of
        # the throwaway venv (copying bin/ alone breaks the binary), then point
        # SOLVER_CBC_PATH at the copied bin/ where cbc itself is.
        dist_dir = Path(cbc_file).parent.parent
        try:
            shutil.copytree(dist_dir, CBC_PREBUILT_DIR, dirs_exist_ok=True)
        except Exception as exc:
            _print_warn("Could not copy CBC into place", str(exc))
            return

    cbc_bin_dir = CBC_PREBUILT_DIR / "bin"
    os.environ["SOLVER_CBC_PATH"] = str(cbc_bin_dir)
    if _upsert_env_var("SOLVER_CBC_PATH", str(cbc_bin_dir)):
        _print_pass("Prebuilt CBC installed", str(cbc_bin_dir))
    else:
        _print_warn(
            "Installed CBC but couldn't write SOLVER_CBC_PATH to .env",
            f"add SOLVER_CBC_PATH={cbc_bin_dir} to .env manually",
        )


def install_solvers(yes: bool = False) -> bool:
    """Install GLPK and CBC solver binaries using OS package managers.

    On macOS, a missing Homebrew (or a declined install) is a non-fatal warning:
    MUIOGO still installs and runs -- the solvers are only needed to solve a model.
    """
    _print_header("Step 3: Solver dependencies (GLPK & CBC)")

    glpk_ok = _resolve_solver_binary("glpsol", "SOLVER_GLPK_PATH") is not None
    cbc_ok = _resolve_solver_binary("cbc", "SOLVER_CBC_PATH") is not None

    if glpk_ok and cbc_ok:
        _print_pass("  Both solvers are already available — skipping.")
        return True

    success = True

    # ── macOS (Homebrew) ──────────────────────────────────────────────────
    if SYSTEM == "Darwin":
        brew = _which("brew")
        if brew is None:
            brew, brew_install_failed = _install_homebrew(yes=yes)
            if brew_install_failed:
                success = False
        if brew is not None:
            if not glpk_ok:
                r = _run([brew, "install", "glpk"], capture_output=True, text=True)
                if r.returncode != 0:
                    # Non-fatal: a failed solver install is a warning, not a hard
                    # error — MUIOGO still runs; solvers are only needed to solve.
                    _print_warn("brew install glpk failed", r.stderr.strip())

            if not cbc_ok:
                if _cbc_bottle_available(brew):
                    # Prebuilt bottle exists (e.g. Apple Silicon) -- fast install.
                    r = _run([brew, "install", "cbc"], capture_output=True, text=True)
                    if r.returncode != 0:
                        _print_warn("brew install cbc failed", r.stderr.strip())
                else:
                    # No prebuilt CBC bottle for this Mac (typically Intel): brew
                    # would compile from source (~6 min, often fails). Skip that and
                    # just install the prebuilt cbcbox binary (fast, no sudo), like
                    # the other solver installs.
                    _install_prebuilt_cbc()

    # ── Linux ─────────────────────────────────────────────────────────────
    elif SYSTEM == "Linux":
        pkg = _detect_linux_pkg_manager()
        if pkg is None:
            _print_fail(
                "No supported package manager found (apt, dnf, pacman)",
                "Install GLPK and CBC manually, then re-run with --check.",
            )
            success = False
        else:
            mgr_name, glpk_cmd, cbc_cmd = pkg
            print(f"  Detected package manager: {mgr_name}")

            if not glpk_ok:
                r = _run(glpk_cmd, capture_output=True, text=True)
                if r.returncode != 0:
                    _print_fail(" ".join(glpk_cmd), r.stderr.strip())
                    success = False

            if not cbc_ok:
                r = _run(cbc_cmd, capture_output=True, text=True)
                if r.returncode != 0:
                    _print_fail(" ".join(cbc_cmd), r.stderr.strip())
                    success = False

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
        if glpk_missing:
            print("  GLPK:  brew install glpk")
        if cbc_missing:
            print("  CBC (COIN-OR):")
            print("    A prebuilt CBC couldn't be installed automatically for this")
            print("    macOS. Try:  brew install cbc   (slow on Intel -- builds from source)")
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
        "--demo-data-only",
        action="store_true",
        help="Install only the demo data and skip every other setup step.",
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

    # Demo data without the rest of the setup, for CI and for topping up an
    # existing checkout: the e2e tests need the CLEWs Demo case on disk.
    if args.demo_data_only:
        return 0 if install_demo_data(force=args.force_demo_data, yes=args.yes) else 1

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

    solver_ok = install_solvers(yes=args.yes)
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
        solver_detail = f"warning: {missing} not installed (optional — see install steps below)"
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
