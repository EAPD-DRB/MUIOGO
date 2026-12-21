"""Run records say which code produced a run, read live (oglink.provenance)."""
import json
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from oglink import manifest, provenance
from oglink.registry import ModelEntry

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _repo(path):
    """A one-commit git repository holding pkg/__init__.py; returns its commit."""
    (path / "pkg").mkdir(parents=True)
    (path / "pkg" / "__init__.py").write_text("__version__ = '1.0'\n")
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git[:3], "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)
    return subprocess.run([*git[:3], "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


@needs_git
def test_git_state_reads_commit_and_uncommitted_changes(tmp_path):
    commit = _repo(tmp_path / "r")
    st = provenance.git_state(str(tmp_path / "r" / "pkg" / "__init__.py"))
    assert st["commit"] == commit and st["uncommitted_changes"] is False
    (tmp_path / "r" / "pkg" / "__init__.py").write_text("__version__ = '1.1'\n")
    assert provenance.git_state(str(tmp_path / "r" / "pkg"))["uncommitted_changes"] is True


def test_git_state_outside_a_repository_is_none(tmp_path):
    assert provenance.git_state(str(tmp_path)) is None
    assert provenance.git_state(None) is None


def test_probe_reports_what_the_interpreter_imports():
    """Probing this interpreter: a stdlib module resolves to a file; a missing one becomes an error
    string, never an exception."""
    entry = ModelEntry(key="x", package="json", env_python=sys.executable)
    out = provenance.probe_og_env(entry)
    assert out["json"]["file"].endswith("__init__.py")
    assert "ogcore" in out


def test_probe_failure_never_raises():
    entry = ModelEntry(key="x", package="json", env_python="/nonexistent/python")
    assert "error" in provenance.probe_og_env(entry)


@needs_git
def test_run_versions_warns_on_each_mismatch(tmp_path, monkeypatch):
    commit = _repo(tmp_path / "model")
    (tmp_path / "model" / "pkg" / "__init__.py").write_text("changed\n")   # uncommitted change
    pkg_file = str(tmp_path / "model" / "pkg" / "__init__.py")
    monkeypatch.setattr(provenance, "probe_og_env", lambda entry: {
        "ogcore": {"version": "0.25.5", "installed_commit": "9d8814fb"},
        "pkg": {"version": "0.4.0", "file": pkg_file}})
    base = tmp_path / "baseline"
    base.mkdir()
    (base / "baseline_meta.json").write_text(json.dumps({"ogcore_version": "0.19.1"}))
    entry = ModelEntry(key="og-x", package="pkg", env_python=sys.executable, version="0" * 40)

    v = provenance.run_versions(entry, str(base))

    assert v["og_model_checkout"]["commit"] == commit
    assert v["og_model_register_commit"] == "0" * 40
    assert v["baseline_ogcore_version"] == "0.19.1"
    text = " ".join(v["warnings"])
    assert "installed-model list" in text          # stale register commit
    assert "uncommitted changes" in text           # dirty checkout
    assert "--rebuild-baseline" in text            # baseline solved with another ogcore


def test_run_versions_is_quiet_when_everything_matches(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "probe_og_env", lambda entry: {
        "ogcore": {"version": "0.25.5", "installed_commit": "9d8814fb"}, "pkg": {}})
    monkeypatch.setattr(provenance, "git_state", lambda path: None)
    entry = ModelEntry(key="og-x", package="pkg", env_python=sys.executable, version=None)
    assert provenance.run_versions(entry, str(tmp_path))["warnings"] == []


def test_manifest_records_versions(tmp_path):
    country = SimpleNamespace(name="X", un_code="1",
                              scenario=SimpleNamespace(name="s", base_dir=None, reform_dir=None,
                                                       og_start_year=2025))
    ctx = SimpleNamespace(provenance=[], concordance=None)
    path = manifest.write_run_manifest(str(tmp_path), "exp", country, ctx,
                                       versions={"linker": {"commit": "abc"}, "warnings": []})
    assert json.loads(open(path).read())["versions"]["linker"]["commit"] == "abc"
