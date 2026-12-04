"""Check release notes with and without the prerelease fallback. Run with uv run pytest tests/build."""

import subprocess
import sys
from pathlib import Path

import pytest

NOTES = Path(__file__).resolve().parents[2] / "tools/build/notes.py"
UNRELEASED = """## Unreleased

Fork summary.

### Changes

- Fork change.

## Upstream release history

Historical text.
"""
VERSIONED = """## {version}

Version summary.

### Changes

- Version change.
"""


def generate(tmp_path, text, version, *flags):
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(NOTES), "--changelog", str(changelog), "--version", version, *flags],
        capture_output=True, text=True,
    )


def test_prerelease_falls_back_to_unreleased(tmp_path):
    result = generate(tmp_path, UNRELEASED, "1.2.3-fsr.1", "--prerelease", "--repository", "fork/project")
    assert result.returncode == 0, result.stderr
    assert "Fork summary." in result.stdout
    assert "- Fork change." in result.stdout
    assert "Package testing for this prerelease is pending." in result.stdout
    assert "fork/project" in result.stdout
    assert "Historical text." not in result.stdout


@pytest.mark.parametrize("version, flags", [("1.2.3", ()), ("1.2.3-fsr.1", ("--prerelease",))])
def test_exact_version_notes_take_precedence(tmp_path, version, flags):
    text = UNRELEASED + VERSIONED.format(version=version) + "\n### Tested\n\n- Packages tested.\n"
    result = generate(tmp_path, text, version, *flags)
    assert result.returncode == 0, result.stderr
    assert "Version summary." in result.stdout
    assert "Packages tested." in result.stdout
    assert "Fork summary." not in result.stdout


def test_stable_release_cannot_use_unreleased(tmp_path):
    result = generate(tmp_path, UNRELEASED, "1.2.3")
    assert result.returncode != 0
    assert "no '## 1.2.3' section" in result.stderr


def test_prerelease_without_either_section_fails(tmp_path):
    result = generate(tmp_path, VERSIONED.format(version="1.2.2"), "1.2.3-fsr.1", "--prerelease")
    assert result.returncode != 0
    assert "no '## 1.2.3-fsr.1' or '## Unreleased' section" in result.stderr


@pytest.mark.parametrize("tested", ["", "\n### Tested\n\nPENDING\n"])
def test_stable_release_requires_completed_test_notes(tmp_path, tested):
    result = generate(tmp_path, UNRELEASED + VERSIONED.format(version="1.2.3") + tested, "1.2.3")
    assert result.returncode != 0
    assert "### Tested" in result.stderr
