"""Physical tree operations for migration of user-selected, quiescent content."""

import contextlib
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import secrets
import re
import shutil
import stat
import sys


class MigrationError(ValueError):
    """The requested migration cannot proceed without losing a guarantee."""


def absolute(value):
    path = Path(value).expanduser()
    if ".." in path.parts:
        raise MigrationError("Use a path without '..'.")
    path = path.absolute()
    # These system aliases are part of the standard macOS filesystem layout.
    if sys.platform == "darwin" and len(path.parts) > 1 and path.parts[1] in {"tmp", "var"}:
        alias = Path("/") / path.parts[1]
        expected = Path("/private") / path.parts[1]
        if alias.resolve() == expected:
            path = expected.joinpath(*path.parts[2:])
    return path


def physical(path):
    """Validate existing path components, including dangling symbolic links."""
    path = absolute(path)
    if path.resolve() != path or path.is_symlink():
        raise MigrationError(f"Symbolic path requires a separate migration: {path}")
    return path


def owned_dir(path):
    path = physical(path)
    st = path.stat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise MigrationError(f"Select a physical directory owned by this user: {path}")
    return path


def private_dir(path):
    path = physical(path)
    path.mkdir(mode=0o700, exist_ok=True)
    owned_dir(path)
    if path.stat().st_mode & 0o077:
        raise MigrationError(f"Migration state needs an owner-only directory: {path}")
    return path


def overlaps(a, b):
    return a == b or a in b.parents or b in a.parents


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def temp_dir(parent):
    p = parent / (".stage-" + secrets.token_hex(12))
    p.mkdir(mode=0o700)
    return p


def write_json(path, data):
    p = path.with_name(".state-" + secrets.token_hex(12))
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(p, path)
        sync_dir(path.parent)
    finally:
        p.unlink(missing_ok=True)


def rename_new(source, destination):
    """Publish a directory without overwriting an existing directory."""
    physical(source.parent)
    physical(destination.parent)
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        result = libc.renamex_np(os.fsencode(source), os.fsencode(destination), 4)  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, os.fsencode(source), -100,
                                os.fsencode(destination), 1)  # RENAME_NOREPLACE
    else:
        raise MigrationError("Exclusive directory moves require macOS or Linux renameat2.")
    if result:
        code = ctypes.get_errno()
        if code in (errno.EEXIST, errno.ENOTEMPTY):
            raise MigrationError(f"Destination already exists: {destination}")
        raise OSError(code, os.strerror(code), str(destination))
    sync_dir(source.parent)
    if source.parent != destination.parent:
        sync_dir(destination.parent)


def denied(name):
    name = name.casefold()
    return (name.startswith(".env") or name in {
        ".git", ".hg", ".svn", ".ssh", ".gnupg", ".aws", ".azure", ".kube",
        ".netrc", ".npmrc", ".pypirc", ".docker", "node_modules", ".venv",
        "auth.json", "credentials.json", "credentials", "secrets", "secrets.json",
        "config.yaml", "config.yml", "state.db", "id_rsa", "id_ed25519", "id_ecdsa",
    } or name.endswith((".sqlite", ".sqlite3", ".db", ".db-wal", ".db-shm", ".pem",
                        ".key", ".p12", ".pfx", ".kdbx", ".keychain-db")))


def check_finder_file(path):
    """Aliases and nonempty resource forks need a native export on macOS."""
    if sys.platform != "darwin":
        return
    getter = ctypes.CDLL(None, use_errno=True).getxattr
    getter.restype = ctypes.c_ssize_t
    for attr in (b"com.apple.ResourceFork", b"com.apple.FinderInfo"):
        size = getter(os.fsencode(path), attr, None, 0, 0, 1)  # XATTR_NOFOLLOW
        if size < 0:
            error = ctypes.get_errno()
            if error in (getattr(errno, "ENOATTR", 93), errno.ENOTSUP):
                continue
            raise OSError(error, os.strerror(error), str(path))
        if attr.endswith(b"ResourceFork") and size > 0:
            raise MigrationError("A resource fork needs a native export before migration.")
        if attr.endswith(b"FinderInfo") and 10 <= size <= 32:
            buffer = ctypes.create_string_buffer(size)
            if getter(os.fsencode(path), attr, buffer, size, 0, 1) != size:
                raise MigrationError("Finder metadata changed during migration.")
            if int.from_bytes(buffer.raw[8:10], "big") & 0x8000:
                raise MigrationError("A Finder alias needs a physical original before migration.")


def signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def inspect_tree(path, dest=None):
    """Hash a whole physical tree. Optionally build a flushed, owner-only copy."""
    owned_dir(path)
    records = {}
    def visit(folder_fd, prefix):
        before = os.fstat(folder_fd)
        for name in sorted(os.listdir(folder_fd)):
            if denied(name) or not name.isprintable():
                raise MigrationError(f"Review unsupported metadata or sensitive filename in {path / prefix}.")
            rel = prefix / name
            info = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
            if info.st_uid != os.getuid() or info.st_dev != before.st_dev:
                raise MigrationError(f"Ownership or filesystem boundary requires review: {rel}")
            if stat.S_ISDIR(info.st_mode):
                records[rel.as_posix()] = None
                if dest is not None:
                    (dest / rel).mkdir(mode=0o700)
                child_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder_fd)
                try:
                    if not os.path.samestat(info, os.fstat(child_fd)):
                        raise MigrationError(f"Directory changed during reading: {rel}")
                    visit(child_fd, rel)
                finally:
                    os.close(child_fd)
                if dest is not None:
                    sync_dir(dest / rel)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                check_finder_file(path / rel)
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder_fd)
                with os.fdopen(fd, "rb") as src, contextlib.ExitStack() as stack:
                    if signature(os.fstat(fd)) != signature(info):
                        raise MigrationError(f"Source changed during reading: {rel}")
                    sink = None
                    if dest is not None:
                        out = os.open(dest / rel, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                        sink = stack.enter_context(os.fdopen(out, "wb"))
                    h = hashlib.sha256()
                    overlap = b""
                    while block := src.read(1024 * 1024):
                        if re.search(rb"-----BEGIN (?:[A-Z0-9 ]{1,32} )?PRIVATE KEY-----", overlap + block):
                            raise MigrationError(f"Private key material needs separate handling: {rel}")
                        overlap = block[-96:]
                        h.update(block)
                        if sink is not None:
                            sink.write(block)
                    if sink is not None:
                        if info.st_mode & 0o100:
                            os.fchmod(sink.fileno(), 0o700)
                        sink.flush()
                        os.fsync(sink.fileno())
                    if signature(os.stat(name, dir_fd=folder_fd, follow_symlinks=False)) != signature(info):
                        raise MigrationError(f"Source changed during reading: {rel}")
                records[rel.as_posix()] = {"sha256": h.hexdigest(), "executable": bool(info.st_mode & 0o100)}
            else:
                raise MigrationError(f"Link or special file requires review: {rel}")
        if signature(os.fstat(folder_fd)) != signature(before):
            raise MigrationError(f"Directory changed during reading: {path / prefix}")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        visit(fd, Path())
        if not os.path.samestat(os.fstat(fd), path.lstat()):
            raise MigrationError("Source root changed during reading.")
    finally:
        os.close(fd)
    if dest is not None:
        sync_dir(dest)
    return records


def snapshot(source, parent):
    """Keep a verified content-addressed copy, also validating an existing copy."""
    manifest = inspect_tree(source)
    fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=True,
                                            separators=(",", ":")).encode()).hexdigest()
    target = parent / fingerprint
    if os.path.lexists(target):
        if inspect_tree(target) != manifest:
            raise MigrationError("A recorded snapshot changed. Preserve both trees and review.")
    else:
        temp = temp_dir(parent)
        try:
            if inspect_tree(source, temp) != manifest or inspect_tree(temp) != manifest:
                raise MigrationError("Source changed while staging. Retry after writers stop.")
            rename_new(temp, target)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
    return target, manifest
