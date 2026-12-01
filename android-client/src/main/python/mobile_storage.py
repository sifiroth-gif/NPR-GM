"""Portable saves and read-only provenance checks for the Android adapters."""
import json
from pathlib import Path
import shutil
import uuid
import zipfile

from npr_mobile import MAX_TREE, atomic, digest_file, extract, ident, load, require


def backup_metadata(source):
    with zipfile.ZipFile(source) as archive:
        entry = archive.getinfo("metadata.json")
        require(entry.file_size <= 1024*1024, "backup_metadata")
        info = json.loads(archive.read(entry))
    require(isinstance(info, dict) and info.get("format") in (
        "npr-mobile-original/1", "npr-mobile-original/2", "bleach-mobile-original/1", "npr-mobile-local/1"), "backup_format")
    return info


def file_inventory(directory):
    for path in sorted(directory.rglob("*")):
        require(not path.is_symlink(), "backup_link")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            yield path.relative_to(directory).as_posix(), path


def write_backup(destination, info, components):
    destination = Path(destination)
    require(not destination.exists(), "export_exists")
    total = 0
    try:
        with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=3, allowZip64=True) as archive:
            hashes = {}
            for prefix, root in components.items():
                for name, path in file_inventory(root):
                    total += path.stat().st_size
                    require(total <= 2*MAX_TREE, "export_limit")
                    key = f"{prefix}/{name}"
                    hashes[key] = digest_file(path)
                    archive.write(path, key)
            archive.writestr("metadata.json", json.dumps(info, ensure_ascii=False))
            archive.writestr("checksums.json", json.dumps(hashes))
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return True


def read_component(source, prefix, destination, *, legacy=False):
    extract(source, destination, prefix=prefix)
    if legacy:
        return
    with zipfile.ZipFile(source) as archive:
        entry = archive.getinfo("checksums.json")
        require(entry.file_size <= 24*1024*1024, "backup_inventory")
        expected = json.loads(archive.read(entry))
    require(isinstance(expected, dict), "backup_inventory")
    by_prefix = {name.removeprefix(prefix+"/"): sha for name, sha in expected.items() if name.startswith(prefix+"/")}
    actual = {name: digest_file(path) for name, path in file_inventory(destination)}
    require(actual == by_prefix, "backup_checksum")


def revision(value):
    require(isinstance(value, str) and len(value) == 40 and all(c in "0123456789abcdef" for c in value), "backup_revision")
    return value


def trusted_code(root, previous, code_revision, trusted_zip, *, backup=None):
    """Use previously installed code or a new ZIP fetched from the fixed repository."""
    if previous.get("code_revision") == code_revision:
        name = previous.get("code_dir", "code")
        if name != "code":
            require(isinstance(name,str) and name.startswith("code-"), "engine_missing")
            ident(name.removeprefix("code-"))
        code = root/name
        require(code.is_dir(), "engine_missing")
        return name, code, False
    require(bool(trusted_zip) or backup is not None, "trusted_code_required")
    name = "code-" + str(uuid.uuid4())
    code = root/name
    try:
        if trusted_zip:
            extract(trusted_zip, code)
        else:
            from mobile_engine import verify_code
            extract(backup, code, prefix="code")
            verify_code(code, code_revision)
    except BaseException:
        shutil.rmtree(code, ignore_errors=True)
        raise
    return name, code, True


def restore(root, source, trusted_zip, replace, format_names, validate):
    root = Path(root)
    pointer = root/"current.json"
    old = load(pointer) if pointer.is_file() else {}
    require(replace or not old, "restore_requires_confirmation")
    meta = backup_metadata(source)
    require(meta["format"] in format_names, "backup_campaign")
    code_revision = revision(meta.get("code_revision"))
    state_revision = revision(meta.get("state_revision"))
    count = meta.get("local_turns")
    require(type(count) is int and count >= 0, "backup_turns")
    generation = str(uuid.uuid4())
    state = root/"states"/generation
    state.parent.mkdir(parents=True, exist_ok=True)
    code_name, code, fresh = trusted_code(root, old, code_revision, trusted_zip, backup=source)
    try:
        read_component(source, "state", state, legacy=meta["format"] == "npr-mobile-original/1")
        updated = validate(code, state, meta)
        updated.update(generation=generation, code_dir=code_name, code_revision=code_revision,
                       state_revision=state_revision, local_turns=count)
        if old:
            updated["previous"] = old["generation"]
        atomic(pointer, updated)
    except BaseException:
        shutil.rmtree(state, ignore_errors=True)
        if fresh:
            shutil.rmtree(code, ignore_errors=True)
        raise
    return updated
