"""Portable cold file snapshots. Database backup and host bindings are separate."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
from contextlib import contextmanager

from .migration_fs import check_finder_file, physical, rename_new, sync_dir, write_json
from .workspace import CONTROL, init_workspace, validate

EXCLUDED = frozenset((CONTROL, ".gbrain-runtime", ".shared-folder-gbrain"))
SCHEMA = "shared-folder-files/1"

def stamp(item):
    return (item.st_dev, item.st_ino, item.st_mode, item.st_size,
            item.st_mtime_ns, item.st_ctime_ns, item.st_nlink)


def file_digest(fd, target, mode):
    digest = hashlib.sha256()
    with os.fdopen(os.dup(fd), "rb") as stream:
        out = None
        try:
            if target is not None:
                out = os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb")
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
                if out is not None:
                    out.write(chunk)
            if out is not None:
                out.flush()
                os.fchmod(out.fileno(), 0o700 if mode & stat.S_IXUSR else 0o600)
                os.fsync(out.fileno())
        finally:
            if out is not None:
                out.close()
    return digest.hexdigest()


def walk(source, dest, workspace, read_contents):
    """Bind reads to directory descriptors and reject a replaced or changing tree."""
    stamps = {}
    rows = {}

    def visit(folder_fd, prefix):
        directory_stamp = stamp(os.fstat(folder_fd))
        stamps[prefix.as_posix()] = directory_stamp
        for name in sorted(os.listdir(folder_fd)):
            if not prefix.parts and name in EXCLUDED:
                if workspace:
                    continue
                raise ValueError("Snapshot contains reserved workspace control state.")
            rel = prefix / name
            key = rel.as_posix()
            entry = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
            is_dir = stat.S_ISDIR(entry.st_mode)
            if not is_dir and not stat.S_ISREG(entry.st_mode):
                raise ValueError(f"Expected a physical file or directory: {key}")
            if not is_dir and entry.st_nlink != 1:
                raise ValueError(f"Review a multiply-linked file before backup: {key}")
            expected = stamp(entry)
            stamps[key] = expected
            target = dest / rel if dest is not None else None
            options = os.O_RDONLY | os.O_NOFOLLOW | (os.O_DIRECTORY if is_dir else os.O_NONBLOCK)
            fd = os.open(name, options, dir_fd=folder_fd)
            try:
                if stamp(os.fstat(fd)) != expected:
                    raise ValueError(f"Entry changed before copying: {key}")
                if is_dir:
                    if target is not None:
                        target.mkdir(mode=0o700)
                    rows[key] = {"kind": "directory"}
                    visit(fd, rel)
                elif read_contents:
                    check_finder_file(source / rel)
                    digest = file_digest(fd, target, entry.st_mode)
                    rows[key] = {"kind": "file", "bytes": entry.st_size, "sha256": digest,
                                 "executable": bool(entry.st_mode & stat.S_IXUSR)}
                if (stamp(os.fstat(fd)) != expected or
                        stamp(os.stat(name, dir_fd=folder_fd, follow_symlinks=False)) != expected):
                    raise ValueError(f"Entry changed during copying: {key}")
            finally:
                os.close(fd)
        if stamp(os.fstat(folder_fd)) != directory_stamp:
            raise ValueError("Directory changed during copying. Pause writers and retry.")
        if dest is not None:
            sync_dir(dest / prefix)

    source = physical(source)
    fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        visit(fd, Path())
        if stamp(source.lstat()) != stamps["."]:
            raise ValueError("Source directory was replaced during copying.")
    finally:
        os.close(fd)
    return stamps, rows


def collect(source, dest=None, workspace=False):
    before, rows = walk(source, dest, workspace, read_contents=True)
    after, _ = walk(source, None, workspace, read_contents=False)
    if before != after:
        raise ValueError("The tree changed during copying. Pause writers and retry.")
    return rows


def disjoint(a, b):
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise ValueError("The workspace and backup must be in separate directories.")

def new_destination(value):
    p = physical(value)
    if p.exists():
        raise ValueError("Destination already exists. Choose a new path.")
    if not p.parent.is_dir():
        raise ValueError("Create the destination's parent directory first.")
    return p


@contextmanager
def publish_directory(destination):
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".shared-folder-stage-") as tmp:
        stage = Path(tmp) / "ready"
        stage.mkdir(mode=0o700)
        yield stage
        sync_dir(stage)
        rename_new(stage, destination)


def backup(args):
    dest = new_destination(args.to)
    disjoint(args.root, dest)
    with publish_directory(dest) as stage:
        data = stage / "data"
        data.mkdir(mode=0o700)
        rows = collect(args.root, data, workspace=True)
        if collect(data) != rows:
            raise ValueError("Copied file contents differed.")
        manifest = {"format": SCHEMA, "entries": rows, "excluded_host_state": sorted(EXCLUDED),
                    "gbrain_database_included": False}
        write_json(stage / "snapshot.json", manifest)
    return {"status": "backed_up", "path": str(dest), "entries": len(rows),
            "gbrain_database_included": False}

def restore(args):
    source = physical(args.source)
    index = physical(source / "snapshot.json")
    data = physical(source / "data")
    if not data.is_dir():
        raise ValueError("Expected snapshot.json and a physical data directory.")
    fd = os.open(index, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected a regular, independent manifest.")
        recorded = json.load(stream)
        if stamp(os.fstat(fd)) != stamp(info) or stamp(index.lstat()) != stamp(info):
            raise ValueError("Snapshot manifest changed while reading.")
    if (not isinstance(recorded, dict) or recorded.get("format") != SCHEMA or
            not isinstance(recorded.get("entries"), dict) or
            recorded.get("excluded_host_state") != sorted(EXCLUDED) or
            recorded.get("gbrain_database_included") is not False):
        raise ValueError("Unsupported or malformed snapshot metadata.")
    dest = new_destination(args.root)
    disjoint(dest, source)
    with publish_directory(dest) as stage:
        # Derive all output paths from a walk over real files, never from a manifest string.
        copied = collect(data, stage)
        entries = recorded["entries"]
        typed_sizes = all(isinstance(row, dict) and (row.get("kind") != "file" or
                          (type(row.get("bytes")) is int and type(row.get("executable")) is bool))
                          for row in entries.values())
        if not typed_sizes or copied != entries or collect(stage) != copied:
            raise ValueError("Snapshot verification failed. The destination has not been installed.")
        with tempfile.TemporaryDirectory(dir=stage.parent) as blank:
            pristine = Path(blank) / "empty"
            init_workspace(pristine)
            (stage / CONTROL).mkdir(mode=0o700)
            collect(pristine / CONTROL, stage / CONTROL)
        validate(stage)
        if stamp(index.lstat()) != stamp(info):
            raise ValueError("Snapshot manifest changed during restore.")
    return {"status": "restored", "root": str(dest), "entries": len(copied),
            "next": "Reattach agents and restore the separate GBrain snapshot if used."}

def add_commands(sub):
    cmd = sub.add_parser("backup", help="Take a verified private file snapshot outside the workspace")
    cmd.add_argument("--to", type=Path, required=True)
    cmd.set_defaults(func=backup)
    cmd = sub.add_parser("restore", help="Restore a verified file snapshot to a new workspace root")
    cmd.add_argument("--from", dest="source", type=Path, required=True)
    cmd.set_defaults(func=restore)
