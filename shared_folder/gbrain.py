"""Publish one approved Wiki map to an explicitly selected native GBrain source."""
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import uuid

STATE = ".shared-folder-gbrain"
RUNTIME = ".gbrain-runtime"
PREFIXES = {"project": "shared-folder/projects/", "wiki": "shared-folder/wiki/"}
MAX_MAP = 96 * 1024
PROJECT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\Z")
SOURCE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    if path.resolve() != path or not path.is_dir() or path.stat().st_uid != os.getuid():
        raise ValueError(f"Expected a physical directory owned by this account: {path}")
    if path.stat().st_mode & 0o077:
        raise ValueError(f"Restrict this private directory to its owner (0700): {path}")
    return path


def checked_file(path, limit):
    if path != path.resolve():
        raise ValueError(f"Expected a physical file: {path}")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise ValueError(f"Expected one regular file of at most {limit} bytes: {path}")
        data = stream.read(limit + 1)
        after = path.lstat()
        if (len(data) > limit or not os.path.samestat(before, after)
                or before.st_mtime_ns != after.st_mtime_ns or before.st_size != after.st_size):
            raise ValueError("File changed during read; retry with its current contents.")
    return data


def read_json(path):
    return json.loads(checked_file(path, 1024 * 1024))


def save(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


@contextmanager
def locked(root):
    state = private_dir(root / STATE)
    fd = os.open(state / "operation.lock", os.O_RDWR | os.O_NOFOLLOW | os.O_CREAT, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Invalid GBrain operation lock.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield state
    finally:
        os.close(fd)


def binary_path(binary):
    item = os.fspath(binary) if binary else shutil.which("gbrain")
    if not item:
        raise ValueError("Install the upstream GBrain CLI or supply --binary /path/to/gbrain.")
    path = Path(item).expanduser().resolve(strict=True)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("The selected GBrain executable cannot be run.")
    return str(path)


def native(conn, *args, stdin=None, missing=False):
    home = Path(conn["home"])
    if not home.is_dir() or home.resolve() != home:
        raise ValueError("The configured GBRAIN_HOME no longer exists at its physical path.")
    # Pin the actual local database. Inherited credentials, HOME, a caller's
    # .env, GBRAIN_URL or a prior agent's source must not redirect this write.
    environment = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home),
                   "GBRAIN_HOME": str(home), "GBRAIN_SOURCE": conn["source"]}
    try:
        proc = subprocess.run([conn["binary"], *args, "--json"], cwd=home, env=environment,
                              input=stdin, text=True, capture_output=True, timeout=240, umask=0o077)
    except subprocess.TimeoutExpired as error:
        raise ValueError("GBrain timed out. Keep any pending receipt and retry the same command.") from error
    try:
        result = json.loads(proc.stdout)
    except ValueError as error:
        raise ValueError(f"GBrain {args[0]} returned no JSON (exit {proc.returncode}). "
                         "Check the installed CLI version and whether another client holds the database.") from error
    if missing and proc.returncode and isinstance(result, dict) and result.get("code") == "page_not_found":
        return None
    if proc.returncode:
        code = (result.get("code") or result.get("reason")) if isinstance(result, dict) else None
        code = code or "native_error"
        raise ValueError(f"GBrain {args[0]} refused the request ({code}).")
    return result


def inspect(conn):
    config = read_json(Path(conn["home"]) / ".gbrain" / "config.json")
    if config.get("engine") != "pglite":
        raise ValueError("This adapter supports local PGLite. Use the existing owner's connector for other engines.")
    database = Path(config.get("database_path", ""))
    if not database.is_absolute() or database.resolve() != database or not database.is_dir():
        raise ValueError("The configured local database is missing or indirect; the existing setup was preserved.")
    rows = native(conn, "sources", "list").get("sources", [])
    source = next((row for row in rows if row["id"] == conn["source"]), None)
    if not source or source.get("archived") or source.get("mirror_read_only"):
        raise ValueError("Select an existing, active, writable GBrain source approved for the team.")
    return database


def connection(state):
    path = state / "connection.json"
    if not path.exists():
        raise ValueError("Connect first with gbrain init or gbrain attach.")
    conn = read_json(path)
    # Resolve the actual config on every open; restored/moved connections should
    # be reattached explicitly instead of falling back to another local brain.
    configuration = read_json(Path(conn["home"]) / ".gbrain" / "config.json")
    database = Path(configuration.get("database_path", ""))
    if configuration.get("engine") != "pglite" or str(database) != conn["database"] or not database.is_dir() or database.resolve() != database:
        raise ValueError("The selected native database changed; review the connection before continuing.")
    return conn


def connect(args, state):
    name = args.gbrain_action
    location = args.root / RUNTIME if name == "init" else args.home.expanduser().absolute()
    if location != location.resolve():
        raise ValueError("Choose the physical GBRAIN_HOME directory.")
    source = "default" if name == "init" else args.source
    if not SOURCE_ID.fullmatch(source):
        raise ValueError("Choose one literal local source ID.")
    conn = {"home": str(location), "source": source, "binary": binary_path(args.binary)}
    cfg = state / "connection.json"
    if cfg.exists():
        old = connection(state)
        if any(old[k] != v for k, v in conn.items()):
            raise ValueError("This workspace already has a different connection.")
        inspect(old)
        return {"status": "connected", "home": str(location), "source": source}
    if name == "init":
        # Existing data is adopted only via the explicit attach entry point.
        if location.exists() and (not location.is_dir() or any(location.iterdir())):
            raise ValueError("Native files already exist here. Inspect them and use gbrain attach --home for an initialized database.")
        private_dir(location)
        r = native(conn, "init", "--pglite", "--db-only", "--no-embedding", "--non-interactive")
        if r.get("status") != "success" or r.get("engine") != "pglite":
            raise ValueError("Native PGLite initialization did not complete.")
    conn["database"] = str(inspect(conn))
    save(cfg, conn)
    return {"status": "connected", "home": str(location), "source": source}


def wiki_leaf(page):
    if not isinstance(page, str) or not page or not page.isprintable():
        raise ValueError("Supply the relative Markdown path inside Wiki/Imported.")
    leaf = Path(page)
    if leaf.is_absolute() or leaf.suffix.lower() != ".md" or any(x.startswith(".") for x in leaf.parts):
        raise ValueError("Select one physical Markdown page inside Wiki/Imported.")
    return leaf


@dataclass(frozen=True)
class Document:
    key: str
    kind: str = "project"

    def __post_init__(self):
        if self.kind not in ("project", "wiki") or not PROJECT_ID.fullmatch(self.key):
            raise ValueError("Invalid source ID.")

    @property
    def slug(self):
        return PREFIXES[self.kind] + self.key

    def checkpoint(self, state):
        return state / f"{self.kind}-{self.key}.json"

    def local(self, root, page=None):
        if self.kind == "project":
            relative = Path("Wiki", "Projects", self.key, "brief.md")
        else:
            relative = Path("Wiki", "Imported") / wiki_leaf(page)
        path = root / relative
        raw = checked_file(path, MAX_MAP)
        text = raw.decode("utf-8")
        if not text.strip() or "\0" in text:
            raise ValueError("The approved source must be nonempty UTF-8 Markdown.")
        fingerprint = digest(raw)
        # Quote the native projection so embedded frontmatter and Timeline
        # headings do not change its envelope. Wikilinks remain searchable.
        quoted = "\n".join("> " + line if line else ">" for line in text.splitlines())
        content = (f"# {self.key}\n\nSource: {relative.as_posix()}\n\nSHA-256: {fingerprint}\n\n"
                   + quoted).strip()
        return {"file": str(path), "sha256": fingerprint, "body": content}


def get_page(conn, document):
    row = native(conn, "get", document.slug, "--source-id", conn["source"], "--include-content",
                 "--include-deleted", missing=True)
    if row is None:
        return None
    if (row.get("slug") != document.slug or row.get("source_id") != conn["source"]
            or not row.get("revision") or row.get("deleted_at")):
        raise ValueError("The native page is unavailable, deleted or belongs to another source.")
    return row


def matches(page, item):
    return page is not None and page.get("compiled_truth") == item["body"] and not page.get("timeline")


def verify_page(document, item, receipt, page):
    if not receipt or "revision" not in receipt:
        raise ValueError("No confirmed registration for this source.")
    if receipt["sha256"] != item["sha256"]:
        raise ValueError("The physical Wiki source changed. Review it and register the approved edition.")
    if not matches(page, item) or page["revision"] != receipt["revision"]:
        raise ValueError("The GBrain page differs from the confirmed edition. Inspect both originals.")
    key_label = "project_id" if document.kind == "project" else "wiki_id"
    return {"status": "verified", key_label: document.key, "file": item["file"],
            "sha256": item["sha256"], "revision": page["revision"], "slug": page["slug"]}


def command_document(args):
    return Document(args.project, "wiki" if args.gbrain_action.startswith("wiki-") else "project")


def register(args, state, conn):
    document = command_document(args)
    checkpoint = document.checkpoint(state)
    receipt = read_json(checkpoint) if checkpoint.exists() else {}
    approved_path = receipt.get("page")
    if args.gbrain_action == "wiki-register":
        if not args.approve_team:
            raise ValueError("Review this Wiki page and explicitly confirm its team audience.")
        selected = Path(args.page).as_posix()
        if approved_path is not None and approved_path != selected:
            raise ValueError("This Wiki ID is already bound to a different page.")
        approved_path = selected
    item = document.local(args.root, approved_path)
    route = {"page": approved_path} if approved_path else {}
    page = get_page(conn, document)
    if args.gbrain_action in ("verify", "wiki-verify"):
        return verify_page(document, item, receipt, page)

    pending = receipt.get("pending")
    if page and matches(page, item):
        if receipt.get("revision") == page["revision"] or (pending and pending["sha256"] == item["sha256"]) or args.adopt_identical:
            save(checkpoint, {**route, "revision": page["revision"], "sha256": item["sha256"]})
            return verify_page(document, item, read_json(checkpoint), page)
    if page and (not receipt.get("revision") or page["revision"] != receipt["revision"]):
        raise ValueError("The target page already exists or changed externally. No write; review the original. "
                         "--adopt-identical can bind an exact restored projection.")
    if not page and receipt.get("revision"):
        raise ValueError("Previously registered GBrain page is missing; review the database.")
    if pending and pending["sha256"] != item["sha256"]:
        pending = None
    pending = pending or {"sha256": item["sha256"], "request": str(uuid.uuid4())}
    save(checkpoint, {**receipt, **route, "pending": pending})
    command = ["put", document.slug, "--source-id", conn["source"],
               "--request-id", pending["request"], "--reason", "Register reviewed shared-folder Wiki source",
               "--content-origin", "tool_output"]
    if page:
        command += ["--expected-revision", page["revision"]]
    result = native(conn, *command, stdin=item["body"] + "\n")
    confirmed = get_page(conn, document)
    if (result.get("state") != "committed" or not matches(confirmed, item)
            or confirmed["revision"] != result.get("revision")):
        raise ValueError("Native write not confirmed. Inspect the page and retry the same registration.")
    save(checkpoint, {**route, "revision": confirmed["revision"], "sha256": item["sha256"]})
    # The user may have edited the physical source during the native write.
    current = document.local(args.root, approved_path)
    return verify_page(document, current, read_json(checkpoint), confirmed)


def known_document(slug, source, state, conn):
    if source == conn["source"]:
        for kind, prefix in PREFIXES.items():
            if slug.startswith(prefix) and PROJECT_ID.fullmatch(slug[len(prefix):]):
                document = Document(slug[len(prefix):], kind)
                if document.checkpoint(state).is_file():
                    return document
    return None


def checked_result(document, root, state, conn):
    receipt = read_json(document.checkpoint(state))
    try:
        item = document.local(root, receipt.get("page"))
        return verify_page(document, item, receipt, get_page(conn, document))
    except (ValueError, FileNotFoundError):
        return {"slug": document.slug, "status": "needs-review"}


def grouped(found):
    return {"projects": [value for doc, value in found.items() if doc.kind == "project"],
            "wiki": [value for doc, value in found.items() if doc.kind == "wiki"]}


def search(args, state, conn):
    if not args.query.strip() or args.query.startswith("-"):
        raise ValueError("Supply search words.")
    results = native(conn, "search", args.query, "--source-id", conn["source"], "--match", "keyword", "--limit", "100")
    found = {}
    for row in results if isinstance(results, list) else results.get("results", []):
        document = known_document(row.get("slug", ""), row.get("source_id"), state, conn)
        if document and document not in found:
            found[document] = checked_result(document, args.root, state, conn)
    return {"status": "searched", "mode": "keyword", "window": 100, **grouped(found)}


def related(args, state, conn):
    origin = command_document(args)
    receipt = read_json(origin.checkpoint(state))
    item = origin.local(args.root, receipt.get("page"))
    verify_page(origin, item, receipt, get_page(conn, origin))
    edges = native(conn, "graph", origin.slug, "--depth", "1", "--direction", "both", "--source-id", conn["source"])
    found, links = {}, []
    for edge in edges:
        left = known_document(edge["from_slug"], edge["from_source_id"], state, conn)
        right = known_document(edge["to_slug"], edge["to_source_id"], state, conn)
        if not left or not right or origin not in (left, right):
            continue
        for doc in (left, right):
            if doc not in found:
                found[doc] = checked_result(doc, args.root, state, conn)
        links.append({"from": left.slug, "to": right.slug, "type": edge["link_type"]})
    return {"status": "graph", "edges": links, **grouped(found)}


def archive_hash(path):
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Expected a native archive file.")
        hasher = hashlib.sha256()
        while block := stream.read(1024 * 1024):
            hasher.update(block)
        after = path.lstat()
        if not os.path.samestat(before, after) or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
            raise ValueError("Archive changed while computing its checksum.")
    return hasher.hexdigest()


def sidecar_path(archive):
    return archive.with_name(archive.name + ".registrations.json")


def registry(state, conn, archive):
    rows = []
    pending = 0
    for kind in PREFIXES:
        for path in sorted(state.glob(f"{kind}-*.json")):
            key = path.stem[len(kind) + 1:]
            document = Document(key, kind)
            receipt = read_json(document.checkpoint(state))
            if receipt.get("pending"):
                pending += 1
            if not receipt.get("revision"):
                continue
            row = {"kind": kind, "id": key, "sha256": receipt["sha256"]}
            if kind == "wiki":
                row["page"] = wiki_leaf(receipt.get("page")).as_posix()
            rows.append(row)
    return {"format": "shared-folder-gbrain-registrations-v1", "source": conn["source"],
            "archive_sha256": archive_hash(archive), "registrations": rows,
            "pending_at_backup": pending}


def publish_new(source, target):
    try:
        os.link(source, target)
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
            raise
        # Some USB filesystems lack hardlinks. Exclusive creation still
        # protects existing files. A partial copy fails the archive checksum.
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        created = os.fstat(fd)
        try:
            with os.fdopen(fd, "wb") as output, source.open("rb") as original:
                shutil.copyfileobj(original, output)
                output.flush()
                os.fsync(output.fileno())
        except BaseException:
            remove_if_same(target, created)
            raise
        return created
    return source.stat()


def remove_if_same(path, expected):
    try:
        actual = path.lstat()
    except FileNotFoundError:
        return
    if os.path.samestat(actual, expected):
        path.unlink()


def read_registry(archive):
    records = json.loads(checked_file(sidecar_path(archive), 16 * 1024 * 1024))
    if (not isinstance(records, dict) or records.get("format") != "shared-folder-gbrain-registrations-v1"
            or records.get("archive_sha256") != archive_hash(archive)
            or not isinstance(records.get("pending_at_backup"), int)
            or not isinstance(records.get("registrations"), list)):
        raise ValueError("The registration list and native archive do not match.")
    return records


def backup(args, state, conn):
    path = args.out.expanduser().absolute()
    sidecar = sidecar_path(path)
    if (path != path.resolve() or os.path.lexists(path) or os.path.lexists(sidecar) or not path.parent.is_dir()
            or path.is_relative_to(args.root) or path.is_relative_to(Path(conn["home"]))):
        raise ValueError("Choose a new archive and registrations filename outside the workspace and native brain.")
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        archive = Path(tmp) / "native.gbrain"
        manifest = Path(tmp) / "registrations.json"
        reply = native(conn, "backup", "create", "--output", str(archive))
        if not reply.get("ok") or not archive.is_file():
            raise ValueError("Native backup was not confirmed.")
        records = registry(state, conn, archive)
        save(manifest, records)
        if manifest.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Registrations sidecar exceeds this release's 16 MiB limit.")
        # Both final names are create-only. Publish the archive last so its
        # presence means both files were installed when this call succeeds.
        sidecar_stat = publish_new(manifest, sidecar)
        try:
            publish_new(archive, path)
        except OSError:
            remove_if_same(sidecar, sidecar_stat)
            raise
    return {"status": "archived", "archive": str(path), "registrations": str(sidecar),
            "confirmed_count": len(records["registrations"]), "pending_count": records["pending_at_backup"],
            "engine": "pglite", "scope": "sensitive full native database and registration list; copy workspace separately"}


def rebind(args, state, conn):
    archive = args.archive.expanduser().absolute()
    if archive.resolve() != archive or not archive.is_file():
        raise ValueError("Choose the physical archive matching the registrations sidecar.")
    records = read_registry(archive)
    if records.get("source") != conn["source"]:
        raise ValueError("Attach the same source ID as the one in the registration list.")
    # Validate every physical source and every native projection before binding
    # any receipt. A crash between local writes can be retried on the same set.
    planned = {}
    for row in records["registrations"]:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("kind"), str)
                or not isinstance(row.get("sha256"), str)):
            raise ValueError("Invalid source entry in registration list.")
        document = Document(row["id"], row["kind"])
        checkpoint = document.checkpoint(state)
        if checkpoint in planned:
            raise ValueError("Duplicate ID in registrations.")
        page = row.get("page")
        item = document.local(args.root, page)
        native_page = get_page(conn, document)
        if row["sha256"] != item["sha256"] or not matches(native_page, item):
            raise ValueError(f"Archive registration differs from physical or native content: {document.slug}")
        receipt = {"sha256": item["sha256"], "revision": native_page["revision"]}
        if document.kind == "wiki":
            receipt["page"] = page
        if checkpoint.exists() and read_json(checkpoint) != receipt:
            raise ValueError(f"A different local registration already exists: {document.slug}")
        planned[checkpoint] = receipt
    for checkpoint, receipt in planned.items():
        if not checkpoint.exists():
            save(checkpoint, receipt)
    return {"status": "rebound", "confirmed_count": len(planned),
            "pending_at_backup": records["pending_at_backup"], "source": conn["source"]}


def run(args):
    with locked(args.root) as state:
        if args.gbrain_action in ("init", "attach"):
            return connect(args, state)
        if args.gbrain_action == "restore":
            archive = args.archive.expanduser().absolute()
            target = args.into.expanduser().absolute()
            if (not archive.is_file() or archive != archive.resolve() or target != target.resolve()
                    or target.exists() or target.is_relative_to(args.root) or not target.parent.is_dir()):
                raise ValueError("Use an existing physical archive and a new external GBRAIN_HOME in an existing directory.")
            if os.path.lexists(sidecar_path(archive)):
                read_registry(archive)
            # A fresh scratch home prevents native defaults from resolving
            # against the operator's installed database.
            with tempfile.TemporaryDirectory() as tmp:
                conn = {"binary": binary_path(args.binary), "home": str(Path(tmp).resolve()), "source": "default"}
                res = native(conn, "backup", "restore", str(archive), "--into", str(target))
            if not res.get("ok") or not (target / ".gbrain" / "config.json").is_file():
                raise ValueError("Native restore did not confirm the new database.")
            return {"status": "restored", "home": str(target), "mode": "new-brain",
                    "next": "Review restored authority and explicitly attach it from the restored workspace."}
        conn = connection(state)
        if args.gbrain_action == "backup":
            return backup(args, state, conn)
        if args.gbrain_action == "rebind":
            return rebind(args, state, conn)
        if args.gbrain_action == "search":
            return search(args, state, conn)
        if args.gbrain_action in ("related", "wiki-related"):
            return related(args, state, conn)
        return register(args, state, conn)


def add_commands(subparsers):
    parser = subparsers.add_parser("gbrain", help="Connect the approved team Wiki to native GBrain")
    actions = parser.add_subparsers(dest="gbrain_action", required=True)
    init = actions.add_parser("init", help="Create a new isolated keyless local PGLite")
    init.add_argument("--binary", type=Path)
    attach = actions.add_parser("attach", help="Bind an existing explicitly chosen local PGLite")
    attach.add_argument("--home", type=Path, required=True, help="GBRAIN_HOME, the parent of .gbrain/config.json")
    attach.add_argument("--source", default="default")
    attach.add_argument("--binary", type=Path)
    for verb in ("register", "verify", "wiki-register", "wiki-verify"):
        cmd = actions.add_parser(verb)
        cmd.add_argument("project")
        if verb == "wiki-register":
            cmd.add_argument("--page", required=True, help="Path relative to Wiki/Imported")
            cmd.add_argument("--approve-team", required=True, action="store_true")
        if verb in ("register", "wiki-register"):
            cmd.add_argument("--adopt-identical", action="store_true")
    actions.add_parser("search").add_argument("query")
    actions.add_parser("related", help="Verified registered projects linked to this one").add_argument("project")
    actions.add_parser("wiki-related", help="Inspect links of a registered migrated Wiki page").add_argument("project")
    arch = actions.add_parser("backup", help="Create a native archive after quiescing all external writers")
    arch.add_argument("--out", type=Path, required=True)
    actions.add_parser("rebind", help="Verify and rebind the restored registration list").add_argument("--archive", type=Path, required=True)
    restore = actions.add_parser("restore", help="Restore through GBrain into a new empty destination")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--into", type=Path, required=True)
    restore.add_argument("--binary", type=Path)
    parser.set_defaults(func=run)
