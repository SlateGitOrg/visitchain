import hashlib
import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import settings

from visitchain.synth import generate

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures" / "collection"

settings.register_profile("ci", derandomize=True, database=None, deadline=None, max_examples=60)
settings.load_profile("ci")


def pytest_configure(config):
    scratch = ROOT / ".tmp" / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(scratch)


def file_hashes(root: Path) -> dict[str, str]:
    """SHA-256 of every file under root, keyed by relative path."""
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture(scope="session")
def synth_dir(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("synth")
    generate(out)
    return out


@pytest.fixture(scope="session")
def truth(synth_dir) -> dict:
    return json.loads((synth_dir / "ground_truth.json").read_text(encoding="utf-8"))


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES
