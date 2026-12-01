"""Pinned original NPR source used by offline campaigns and backup verification."""
from contextlib import contextmanager
import fcntl
import hashlib
import importlib
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile

from npr_mobile import extract, require

NPR_REVISION = "73761bcf64ef6a62e63b4d44cf8d714ddcb7dd9f"
# Fingerprints are over sorted path / Git-blob SHA pairs. Executable data in a
# backup requires an independently known fingerprint; archive metadata is not trust.
CODE_FINGERPRINTS = {
    NPR_REVISION: "89e45846e43b05955ebef116c0fbde191421aa358b3fe69c8b40bff5a20c16ae",
    "74953c6e6970dee1d01332574e352862f01d9e3a": "c67fc6c7008a22fd32a05c55e8df1651bb7f31398ab9181dccd5bd8014eee79f",
}
PACKAGE = "npr_bundled_engine"


@contextmanager
def publish_database(path):
    # Android denies hard links to app data. Publish the completed database with
    # an atomic rename, holding a directory lock to avoid replacing a save.
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        if os.path.lexists(path):
            raise FileExistsError(path)
        with tempfile.TemporaryDirectory(prefix=".database-", dir=path.parent) as stage:
            temporary = Path(stage) / path.name
            temporary.touch(exist_ok=False)
            yield temporary
            temporary.rename(path)
    finally:
        os.close(directory)


def verify_code(directory, revision):
    from mobile_storage import file_inventory
    expected = CODE_FINGERPRINTS.get(revision)
    require(expected is not None, "trusted_code_required")
    digest = hashlib.sha256()
    for name, path in sorted(file_inventory(Path(directory))):
        blob = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                blob.update(block)
        digest.update((name + "\0" + blob.hexdigest() + "\n").encode())
    require(digest.hexdigest() == expected, "backup_engine_checksum")


def install(base, archive):
    base = Path(base)
    directory = base / "npr-engine" / NPR_REVISION
    if not directory.is_dir():
        directory.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
            stage = Path(tmp) / "code"
            extract(archive, stage)
            verify_code(stage, NPR_REVISION)
            stage.rename(directory)
    return str(directory)


def packages(base):
    directory = Path(base) / "npr-engine" / NPR_REVISION / "rpg_engine"
    require((directory / "__init__.py").is_file(), "engine_missing")
    current = sys.modules.get(PACKAGE)
    if current is not None and Path(current.__file__).parent.resolve() != directory.resolve():
        for name in tuple(sys.modules):
            if name == PACKAGE or name.startswith(PACKAGE + "."):
                del sys.modules[name]
    if PACKAGE not in sys.modules:
        spec = importlib.util.spec_from_file_location(PACKAGE, directory / "__init__.py",
                                                      submodule_search_locations=[str(directory)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[PACKAGE] = module
        try:
            spec.loader.exec_module(module)
            sys.modules[PACKAGE + ".engine"].new_database = publish_database
        except BaseException:
            for name in tuple(sys.modules):
                if name == PACKAGE or name.startswith(PACKAGE + "."):
                    del sys.modules[name]
            raise
    return tuple(importlib.import_module(PACKAGE + "." + name) for name in (
        "engine", "world", "continuity", "preparation", "autonomy", "compaction"))
