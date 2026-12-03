"""Inventory and reversible relocation of explicitly selected physical memory trees."""

import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
from urllib.parse import unquote, urlsplit

from .migration_fs import (MigrationError, absolute, inspect_tree, overlaps, owned_dir,
                           physical, private_dir, rename_new, snapshot, sync_dir,
                           temp_dir, write_json)


def label(value):
    if (not value or value.startswith(".") or not value.isprintable()
            or Path(value).name != value or any(c in value for c in "/\\:=")):
        raise MigrationError("Use a single visible name without slashes, ':' or '='.")
    return value


def source_records(args):
    home = physical(absolute(args.hermes_home))
    if home.exists():
        owned_dir(home)
    rows = []

    def add(key, kind, source, target):
        rows.append({"key": key, "kind": kind, "source": str(source), "target": target})

    add("default", "profile", home / "memories", "Agents/default/memories")
    profiles = home / "profiles"
    if os.path.lexists(profiles):
        for profile in sorted(owned_dir(profiles).iterdir()):
            if not profile.name.startswith(".") and (profile.is_dir() or profile.is_symlink()):
                name = label(profile.name)
                key = "profiles/default" if name == "default" else name
                add(key, "profile", profile / "memories", f"Agents/{key}/memories")
    if args.wiki:
        add("wiki", "wiki", absolute(args.wiki), "Wiki/Imported")
    elif os.path.lexists(home / "wiki"):
        add("wiki", "wiki-candidate", home / "wiki", "Wiki/Imported")
    for spec in args.project:
        name, eq, path = spec.partition("=")
        if not eq or not path:
            raise MigrationError("--project takes NAME=/path/to/project")
        add("project:" + label(name), "project", absolute(path), f"Imported projects/{name}")
    return rows


def wiki_boundaries(source, manifest):
    """Catch common Markdown and Wiki path references leaving the selected tree."""
    for item, digest in manifest.items():
        p = source / item
        if not digest or p.suffix.casefold() not in (".md", ".markdown"):
            continue
        with contextlib.ExitStack() as stack:
            parent_fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, parent_fd)
            for part in Path(item).parts[:-1]:
                parent_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
                stack.callback(os.close, parent_fd)
            fd = os.open(p.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
            stream = stack.enter_context(os.fdopen(fd, "rb"))
            if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink != 1:
                raise MigrationError(f"Wiki file changed while checking links: {item}")
            calculated = hashlib.sha256()
            for line in stream:
                calculated.update(line)
                line = line.decode("utf-8-sig")
                refs = [a or b for a, b in re.findall(r"\]\(\s*(?:<([^>]+)>|([^\s)]+))", line)]
                refs.extend(re.findall(r"\[\[([^\]|#]+)", line))
                for ref in refs:
                    url = urlsplit(ref)
                    if url.scheme == "file":
                        raise MigrationError(f"Local file URL in {item}. Review its new route.")
                    if url.scheme or url.netloc or not url.path:
                        continue
                    loc = Path(unquote(url.path))
                    if loc.is_absolute() or not (p.parent / loc).resolve().is_relative_to(source):
                        raise MigrationError(f"External file reference in {item}. Review its new route.")
            if calculated.hexdigest() != digest["sha256"]:
                raise MigrationError(f"Wiki file changed while checking links: {item}")


def validate_source(row, root):
    p = owned_dir(Path(row["source"]))
    if overlaps(p, root) or p in (p.parent, Path.home()) or len(p.parts) < 3:
        raise MigrationError("Select a dedicated source outside the destination.")
    if any(os.path.lexists(parent / ".git") for parent in (p, *p.parents)):
        raise MigrationError("Git working tree detected. Preserve its history and use the Git workflow in docs/migration.md.")
    return p


def inventory(row, root):
    source = validate_source(row, root)
    files = inspect_tree(source)
    if row["kind"] == "profile":
        known = {"MEMORY.md", "USER.md"}
        locks = {k + ".lock" for k in known}
        if any(k not in known | locks or v is None for k, v in files.items()):
            raise MigrationError("Profile has additional memory entries. Review its layout before switching.")
        if any((source / k).stat().st_size for k in files.keys() & locks):
            raise MigrationError("Unexpected memory lock contents. Inspect the profile before switching.")
    if row["kind"].startswith("wiki"):
        wiki_boundaries(source, files)
    return files


def discovery(args):
    rows = source_records(args)
    scope = []
    for row in rows:
        path = Path(row["source"])
        try:
            physical(path)
            if not path.exists():
                status = {"status": "absent"}
            else:
                manifest = inventory(row, absolute(args.root))
                status = {"status": "available", "files": sum(v is not None for v in manifest.values())}
        except (OSError, ValueError, RuntimeError) as exc:
            status = {"status": "review", "reason": str(exc)}
        scope.append({**row, **status})
    return {"sources": scope, "runtime": "Activation, external memory providers, session databases and database-only GBrain pages need their native tools."}


def json_output(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def scan(args):
    json_output(discovery(args))


@contextlib.contextmanager
def locked(root):
    root = owned_dir(root)
    if root.stat().st_mode & 0o077:
        raise MigrationError("Initialize an owner-only memory root before planning a migration.")
    state_root = private_dir(root / ".shared-folder")
    directory = private_dir(state_root / "migrations")
    fd = os.open(directory / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield directory


def select(args):
    rows = source_records(args)
    requested = set(args.profile)
    known = {r["key"] for r in rows if r["kind"] == "profile"}
    if requested - known:
        raise MigrationError("Unknown profile selection. Run scan first.")
    selected = [r for r in rows if (r["kind"] == "profile" and r["key"] in requested)
                or r["kind"] in ("wiki", "project")]
    if not selected:
        raise MigrationError("Select at least one --profile, --wiki, or --project.")
    srcs, targets = [], []
    for row in selected:
        src = validate_source(row, absolute(args.root))
        dest = physical(absolute(args.root) / row["target"])
        if os.path.lexists(dest):
            raise MigrationError(f"An existing destination needs owner review: {dest}")
        if any(overlaps(src, other) for other in srcs) or any(
                overlaps(Path(str(dest).casefold()), old) for old in targets):
            raise MigrationError("Overlapping sources or destinations. Select distinct physical trees.")
        inventory(row, absolute(args.root))
        srcs.append(src)
        targets.append(Path(str(dest).casefold()))
        row.update(phase="planned", source_identity=identity(src))
    return selected


def identity(path):
    st = path.lstat()
    return [st.st_dev, st.st_ino]


def plan(args):
    root = owned_dir(args.root)
    with locked(root) as directory:
        rows = select(args)
        plan_id = "m-" + secrets.token_hex(8)
        folder = private_dir(directory / plan_id)
        state = {"schema": 1, "id": plan_id, "root": str(root), "direction": "forward", "sources": rows}
        for number in range(len(rows)):
            private_dir(folder / str(number))
        write_json(folder / "plan.json", state)
        sync_dir(directory)
    json_output(state)


def exact_link(link, target):
    return link.is_symlink() and Path(os.readlink(link)) == target


def present(path):
    return os.path.lexists(path)


def parent_for(root, path):
    for part in path.relative_to(root).parts:
        root = physical(root / part)
        if not root.exists():
            root.mkdir(mode=0o700)
            sync_dir(root.parent)
        owned_dir(root)
    return root


class Transfer:
    def __init__(self, folder, state, number):
        self.folder = folder
        self.state = state
        self.row = state["sources"][number]
        self.root = Path(state["root"])
        self.source = Path(self.row["source"])
        self.dest = self.root / self.row["target"]
        if not self.source.is_absolute() or not self.dest.is_relative_to(self.root) or ".." in self.dest.parts:
            raise MigrationError("Malformed recorded paths.")
        self.slot = owned_dir(folder / str(number))
        self.legacy = self.source.with_name(f".shared-folder-{state['id']}-{number}-original")
        self.moved_link = self.source.with_name(f".shared-folder-{state['id']}-{number}-link")

    def record(self, **fields):
        self.row.update(fields)
        write_json(self.folder / "plan.json", self.state)

    def stage(self, external):
        if self.row["phase"] not in ("planned", "staged"):
            return
        validate_source(self.row, self.root)
        if identity(self.source) != self.row["source_identity"]:
            raise MigrationError("The selected source was replaced since planning. Review a new plan.")
        if present(self.dest) or present(self.legacy):
            raise MigrationError("Destination or original-snapshot name is already occupied.")
        inventory(self.row, self.root)
        archive = private_dir(self.slot / "stage")
        copied, manifest = snapshot(self.source, archive)
        if external is None:
            external = self.row.get("backup_dir")
        if external:
            base = absolute(external)
            for row in self.state["sources"]:
                if overlaps(base, Path(row["source"])) or overlaps(base, self.root):
                    raise MigrationError("Choose a backup directory outside all source trees and the memory root.")
            known_backup = self.row.get("backup_dir") == str(base)
            if not physical(base).exists():
                if known_backup:
                    raise MigrationError("Reconnect the staged backup directory before cutover.")
                private_dir(base)
            owned_dir(base)
            if known_backup and identity(base) != self.row["backup_identity"]:
                raise MigrationError("Original backup directory is unavailable. Check the selected disk.")
            backup = private_dir(private_dir(base / self.state["id"]) / self.slot.name)
            independent, saved = snapshot(copied, backup)
            if saved != manifest:
                raise MigrationError("Backup differs from the staged source.")
            self.row["backup_dir"] = str(base)
            self.row["backup_identity"] = identity(base)
            self.row["backup_snapshot"] = str(independent)
        self.record(phase="staged", generation=copied.name, manifest=manifest, staged_identity=identity(copied))

    def activate(self):
        phase = self.row["phase"]
        if phase == "active":
            self.verify()
            return
        if phase not in ("staged", "installing"):
            raise MigrationError("Stage the selection before cutover.")
        physical(self.source.parent)
        parent_for(self.root, self.dest.parent)
        staged = self.slot / "stage" / self.row["generation"]
        manifest = self.row["manifest"]
        if phase == "staged":
            if present(self.dest) or present(self.legacy):
                raise MigrationError("A reserved path appeared. Resolve the conflict before switching.")
            if inspect_tree(self.source) != manifest or inspect_tree(staged) != manifest:
                raise MigrationError("Source or staged tree changed. Restage while writers are stopped.")
            self.record(phase="installing")
        if not present(self.dest):
            if identity(staged) != self.row["staged_identity"] or inspect_tree(staged) != manifest:
                raise MigrationError("Staged identity or contents changed.")
            rename_new(staged, self.dest)
        owned_dir(self.dest)
        if identity(self.dest) != self.row["staged_identity"]:
            raise MigrationError("Destination identity changed. Preserve both trees for review.")
        if not present(self.legacy):
            if identity(self.source) != self.row["source_identity"] or inspect_tree(self.source) != manifest:
                raise MigrationError("Source changed during cutover.")
            rename_new(self.source, self.legacy)
        if identity(self.legacy) != self.row["source_identity"] or inspect_tree(self.legacy) != manifest:
            raise MigrationError("The retained original changed. Preserve both trees for review.")
        if not present(self.source):
            if inspect_tree(self.dest) != manifest:
                raise MigrationError("Destination changed before the compatibility route was installed.")
            os.symlink(str(self.dest), self.source, target_is_directory=True)
            sync_dir(self.source.parent)
        if not exact_link(self.source, self.dest):
            raise MigrationError("Old route is occupied by an unexpected object. Both trees were preserved.")
        self.record(phase="active")

    def verify(self):
        stage = self.row["phase"]
        if stage == "active":
            physical(self.source.parent)
            if not exact_link(self.source, self.dest) or self.source.resolve(strict=True) != self.dest:
                raise MigrationError("Compatibility route no longer resolves to the selected physical tree.")
            if identity(self.dest) != self.row["staged_identity"] or identity(self.legacy) != self.row["source_identity"]:
                raise MigrationError("Active directory or retained original identity changed.")
            if inspect_tree(self.legacy) != self.row["manifest"]:
                raise MigrationError("Retained original has divergent edits. Review both trees.")
            current = inspect_tree(self.dest)
            reference = self.row["manifest"]
            changed = sum(k not in current or k not in reference or current[k] != reference[k]
                          for k in current.keys() | reference.keys())
            return {"key": self.row["key"], "phase": stage, "changed_entries": changed, "physical": str(self.dest)}
        if stage in ("installing", "restoring"):
            raise MigrationError(f"Interrupted {stage} step. Pause writers and resume this plan.")
        if stage == "staged":
            source = self.slot / "stage" / self.row["generation"]
            if inspect_tree(source) != self.row["manifest"]:
                raise MigrationError("Staged copy has changed.")
            if self.row.get("backup_snapshot") and inspect_tree(Path(self.row["backup_snapshot"])) != self.row["manifest"]:
                raise MigrationError("Independent snapshot differs from the staged copy.")
        if stage == "restored":
            if identity(self.source) != self.row["restore_identity"] or present(self.dest):
                raise MigrationError("Restored route or archived destination needs review.")
            inspect_tree(self.source)
        return {"key": self.row["key"], "phase": stage}

    def rollback(self):
        phase = self.row["phase"]
        if phase in ("planned", "staged", "restored"):
            return self.verify()
        if phase == "installing":
            self.activate()
            phase = self.row["phase"]
        if phase == "active":
            self.verify()
            if present(self.moved_link):
                raise MigrationError("Reserved rollback route is already occupied.")
            tmp = temp_dir(self.source.parent)
            try:
                current = inspect_tree(self.dest, tmp)
                if inspect_tree(tmp) != current or inspect_tree(self.dest) != current:
                    raise MigrationError("A writer changed the destination during rollback.")
            except BaseException:
                shutil.rmtree(tmp)
                raise
            self.record(phase="restoring", restore_name=tmp.name, restore_identity=identity(tmp),
                        restore_manifest=current)
        tmp = self.source.parent / self.row["restore_name"]
        retained = self.slot / "after-cutover"
        # The old route is parked briefly during the exclusive directory swap.
        if exact_link(self.source, self.dest):
            if inspect_tree(self.dest) != self.row["restore_manifest"] or inspect_tree(tmp) != self.row["restore_manifest"]:
                raise MigrationError("Post-cutover data changed. Preserve both copies and resolve before resuming.")
            rename_new(self.source, self.moved_link)
        if not present(self.source):
            if not exact_link(self.moved_link, self.dest) or identity(tmp) != self.row["restore_identity"]:
                raise MigrationError("Rollback paths changed. Preserve both copies for review.")
            rename_new(tmp, self.source)
        if identity(self.source) != self.row["restore_identity"]:
            raise MigrationError("Former source path was reused. Existing files were preserved.")
        if present(self.dest):
            if (identity(self.dest) != self.row["staged_identity"]
                    or inspect_tree(self.dest) != self.row["restore_manifest"]):
                raise MigrationError("Destination has divergent edits. Preserve both copies for review.")
            rename_new(self.dest, retained)
        if identity(retained) != self.row["staged_identity"]:
            raise MigrationError("Archived destination identity changed.")
        if exact_link(self.moved_link, self.dest):
            self.moved_link.unlink()
            sync_dir(self.source.parent)
        self.record(phase="restored")
        return self.verify()


@contextlib.contextmanager
def profile_locks(ops):
    """Confirm that established native Hermes file locks are idle at cutover."""
    with contextlib.ExitStack() as stack:
        for op in ops:
            if op.row["kind"] != "profile":
                continue
            for directory in (op.source, op.dest):
                if directory.is_symlink() or not directory.is_dir():
                    continue
                for name in ("MEMORY.md.lock", "USER.md.lock"):
                    path = directory / name
                    if not present(path):
                        continue
                    physical(path)
                    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    handle = stack.enter_context(os.fdopen(fd, "rb"))
                    mode = os.fstat(fd)
                    if not stat.S_ISREG(mode.st_mode) or mode.st_size or mode.st_nlink != 1:
                        raise MigrationError("Unexpected memory lock. Inspect the profile before switching.")
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError as exc:
                        raise MigrationError("A Hermes memory writer is active. Pause writers and retry.") from exc
        yield


def run_plan(args):
    root = owned_dir(args.root)
    if not re.fullmatch(r"m-[a-f0-9]{16}", args.plan):
        raise MigrationError("Invalid migration plan ID.")
    with locked(root) as directory:
        folder = owned_dir(directory / args.plan)
        path = physical(folder / "plan.json")
        st = path.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise MigrationError("Migration record has unsafe permissions.")
        state = json.loads(path.read_text(encoding="utf-8"))
        if state["schema"] != 1 or state["root"] != str(root) or state["id"] != args.plan:
            raise MigrationError("This migration was recorded for a different installation.")
        ops = [Transfer(folder, state, i) for i in range(len(state["sources"]))]
        if args.migration_action in {"stage", "migrate"}:
            if state["direction"] != "forward":
                raise MigrationError("This plan was rolled back. Inspect a new plan before switching again.")
            for op in ops:
                op.stage(args.backup_dir)
            if args.migration_action == "migrate":
                with profile_locks(ops):
                    for op in ops:
                        op.activate()
        if args.migration_action == "rollback":
            with profile_locks(ops):
                for op in ops:
                    if op.row["phase"] == "active":
                        op.verify()
                state["direction"] = "rollback"
                write_json(path, state)
                for op in reversed(ops):
                    op.rollback()
        json_output({"id": args.plan, "direction": state["direction"], "sources": [op.verify() for op in ops]})


def add_commands(subparsers):
    default_home = os.environ.get("HERMES_HOME", str(Path.home() / ".hermes"))
    for name, handler in (("scan", scan), ("plan", plan)):
        parser = subparsers.add_parser(name, help="Inspect user-selected Hermes memory sources" if name == "scan"
                                       else "Record an explicit migration selection")
        parser.add_argument("--hermes-home", type=Path, default=Path(default_home))
        parser.add_argument("--wiki", type=Path)
        parser.add_argument("--project", action="append", default=[], metavar="NAME=PATH")
        if name == "plan":
            parser.add_argument("--profile", action="append", default=[], metavar="NAME")
        parser.set_defaults(func=handler)
    for name in ("stage", "migrate", "verify-migration", "rollback"):
        parser = subparsers.add_parser(name, help=f"{name} an existing migration plan")
        parser.add_argument("plan", metavar="PLAN")
        if name in ("stage", "migrate"):
            parser.add_argument("--backup-dir", type=Path, help="Independent physical backup directory")
        if name in ("migrate", "rollback"):
            parser.add_argument("--writers-stopped", action="store_true", required=True,
                                help="All writers to selected trees have been paused")
        parser.set_defaults(func=run_plan, migration_action=name)
