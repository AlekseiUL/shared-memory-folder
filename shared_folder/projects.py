"""Versioned local projects. Only reviewed team maps cross the Wiki boundary."""
import contextlib
import errno
import fcntl
import hashlib
import html
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unicodedata
from urllib.parse import quote

from .extraction import extract


ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
MAX_FILE = 64 * 1024 * 1024
MAX_PACKET = 256 * 1024 * 1024
MAX_ITEMS = 3_000
MAX_MAP = 2 * 1024 * 1024
MAX_MANIFEST = 10_000_000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def output(**fields):
    print(json.dumps(fields, ensure_ascii=False))


def plain_name(value):
    if (not value or not value.strip() or not value.isprintable() or value.startswith(".")
            or "/" in value or "\\" in value or len(value.encode()) > 220):
        raise ValueError("expected a single visible filename or packet name")
    return value


def safe_id(value):
    if not ID.fullmatch(value):
        raise ValueError("project ID must be 1–63 lowercase ASCII letters, digits or hyphens")
    return value


def directory(root, *parts, create=False):
    path = root
    for part in parts:
        path /= part
        if create:
            try:
                path.mkdir(mode=0o700)
            except FileExistsError:
                pass
        if path.is_symlink() or not path.is_dir():
            raise ValueError(f"expected a physical directory: {path}")
    return path


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def regular(path, cap):
    if path.is_symlink():
        raise ValueError("symbolic links are not regular project documents")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        start = os.fstat(fd)
        if not stat.S_ISREG(start.st_mode) or start.st_nlink != 1 or start.st_size > cap:
            raise ValueError("expected one physical file within the size limit")
        data = stream.read(cap + 1)
        end = os.fstat(fd)
        if len(data) != start.st_size or end.st_mtime_ns != start.st_mtime_ns:
            raise ValueError("file changed while reading; retry with a stable copy")
        return data


def atomic(path, data, *, require_absent=False):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"unsafe destination: {path.name}")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".write-", delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            if require_absent:
                # Preserve a file created between the check and publication.
                os.link(tmp_path, path)
                tmp_path.unlink()
            else:
                os.replace(tmp_path, path)
            fsync_dir(path.parent)
        finally:
            tmp_path.unlink(missing_ok=True)


@contextlib.contextmanager
def lock(folder):
    path = folder / ".shared-folder-projects.lock"
    fd = os.open(path, os.O_NOFOLLOW | os.O_RDWR | os.O_CREAT | os.O_NONBLOCK, 0o600)
    try:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError("project lock has an unexpected type")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def project(root, project_id):
    base = directory(root, "Projects", safe_id(project_id))
    meta = json.loads(regular(base / "project.json", 50_000))
    if meta.get("id") != project_id or meta.get("schema") != 1:
        raise ValueError("project metadata does not match its directory")
    return base, meta


def normalize(text):
    return unicodedata.normalize("NFC", text).strip().casefold()


def choose_id(title):
    label = re.sub(r"[^a-z0-9]+", "-", normalize(title)).strip("-")[:36].strip("-")
    return f"{label or 'project'}-{sha(normalize(title).encode())[:14]}"


def href(relative, label):
    return f'<a href="{html.escape(quote(relative, safe="/"), quote=True)}">{html.escape(label)}</a>'


def html_page(title, body):
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;">'
            '<title>' + html.escape(title) + '</title><style>body{font:1.02rem/1.55 system-ui,sans-serif;'
            'max-width:64rem;margin:2rem auto;padding:0 1.25rem}li{margin:.4rem 0}a{color:#075b77}'
            'small,code{overflow-wrap:anywhere}td,th{padding:.3rem .8rem;text-align:left}'
            'th{border-bottom:1px solid #888}</style><main><h1>' + html.escape(title)
            + '</h1>' + body + '</main></html>').encode()


def projects_index(root):
    projects = directory(root, "Projects")
    rows = []
    for candidate in projects.iterdir():
        if ID.fullmatch(candidate.name):
            _, metadata = project(root, candidate.name)
            link = href(candidate.name + "/index.html", metadata["title"])
            rows.append((normalize(metadata["title"]), f'<li>{link} <small>{candidate.name}</small></li>'))
    body = "<p>Owner catalogue · Каталог владельца</p><ul>" + "".join(row for _, row in sorted(rows)) + "</ul>"
    atomic(projects / "index.html", html_page("Projects / Проекты", body))


def project_index(root, base, title):
    def shortcut(path, label):
        if path.exists() and path.resolve() == path:
            return "<li>" + href(os.path.relpath(path, base), label) + "</li>"
        return ""
    links = [shortcut(base / "brief.md", "Private map / Личная карта"),
             shortcut(root / "Wiki" / "Projects" / base.name / "brief.md", "Team Wiki / Карта команды"),
             shortcut(base / "Results", "Private results / Личные результаты"),
             shortcut(root / "TeamResults" / base.name, "Team results / Результаты команды")]
    packets = base / "Packets"
    if packets.is_dir() and packets.resolve() == packets:
        for packet in sorted(packets.iterdir()):
            if packet.is_dir() and packet.resolve() == packet:
                revisions = sorted(p for p in packet.iterdir() if re.fullmatch(r"[0-9]{6}", p.name))
                if revisions:
                    latest = revisions[-1]
                    links.append(shortcut(latest / "index.html", packet.name + " · " + latest.name))
    body = "<p>" + href("../index.html", "All projects / Все проекты") + "</p>"
    body += "<p>ID <code>" + html.escape(base.name) + "</code></p><ul>" + "".join(links) + "</ul>"
    atomic(base / "index.html", html_page(title, body))


def packet_index(doc):
    rows = []
    safe_suffixes = {".md", ".txt", ".csv", ".tsv", ".pdf", ".png", ".jpg", ".jpeg", ".xlsx", ".docx", ".eml"}
    for name, row in doc["files"].items():
        source = href("Originals/" + name, name) if Path(name).suffix.lower() in safe_suffixes else html.escape(name)
        text = href("Text/" + row["text"], "Text") if row.get("text") else "—"
        rows.append("<tr><td>" + source + "</td><td>" + text + "</td><td>" + html.escape(row["status"]) + "</td></tr>")
    body = "<p>" + href("manifest.json", "Manifest / Опись") + " · " + href("Originals/", "Originals / Оригиналы") + "</p>"
    body += "<table><tr><th>Source</th><th>Text</th><th>Status</th></tr>" + "".join(rows) + "</table>"
    if doc["skipped"]:
        skipped = "".join("<li>" + html.escape(n + " — " + why) + "</li>" for n, why in doc["skipped"].items())
        body += "<h2>Skipped / Пропущено</h2><ul>" + skipped + "</ul>"
    return html_page(doc["packet"] + " · " + doc["revision"], body)


def create_project(args):
    title = args.title.strip()
    if not title or len(title) > 200 or not title.isprintable():
        raise ValueError("provide a short, visible project title")
    root = args.root
    project_id = safe_id(args.id) if args.id else choose_id(title)
    projects = directory(root, "Projects", create=True)
    with lock(projects):
        for path in projects.iterdir():
            if not ID.fullmatch(path.name):
                continue
            _, metadata = project(root, path.name)
            if normalize(metadata["title"]) == normalize(title):
                if args.id and metadata["id"] != project_id:
                    raise ValueError("project title already has a different ID")
                with lock(path):
                    project_index(root, path, metadata["title"])
                projects_index(root)
                output(status="existing", id=metadata["id"], path=str(path))
                return
        target = projects / project_id
        if target.exists() or target.is_symlink():
            raise ValueError("project ID already belongs to a different project")
        with tempfile.TemporaryDirectory(dir=projects, prefix=".new-") as temp:
            staged = Path(temp) / "project"
            staged.mkdir(mode=0o700)
            atomic(staged / "project.json", encode({"schema": 1, "id": project_id, "title": title}))
            staged.rename(target)
            fsync_dir(projects)
        with lock(target):
            project_index(root, target, title)
        projects_index(root)
    output(status="created", id=project_id, path=str(target))


def next_team_dir(root, project_id, create=False):
    return directory(root, "Wiki", "Projects", safe_id(project_id), create=create)


def team_dirs(root):
    wiki = directory(root, "Wiki")
    if not (wiki / "Projects").exists() and not (wiki / "Projects").is_symlink():
        return []
    return directory(root, "Wiki", "Projects").iterdir()


def list_projects(args):
    found = []
    sources = team_dirs(args.root) if args.team else directory(args.root, "Projects").iterdir()
    for p in sources:
        if not ID.fullmatch(p.name):
            continue
        if args.team:
            folder = next_team_dir(args.root, p.name)
            brief = folder / "brief.md"
            if not brief.is_file():
                continue
            txt = regular(brief, MAX_MAP).decode("utf-8-sig")
            title = next((s[2:] for s in txt.splitlines() if s.startswith("# ")), p.name)
            path = brief
        else:
            path, metadata = project(args.root, p.name)
            title = metadata["title"]
        if not args.find or normalize(args.find) in normalize(p.name + " " + title):
            found.append({"id": p.name, "title": title, "path": str(path)})
    output(projects=sorted(found, key=lambda entry: entry["id"]))


def skipped_reason(name):
    lower = name.casefold()
    if lower.endswith(".lnk"):
        return "file shortcut"
    if name.startswith(".") or lower in {"__macosx", "thumbs.db", "desktop.ini", "__pycache__"}:
        return "hidden or system entry"
    if (lower in {"credentials.json", "secrets.json", "id_rsa", "id_ed25519", "id_ecdsa",
                  "auth.json", "state.db", "kanban.db"}
            or lower.endswith((".pem", ".p12", ".pfx", ".key", ".keychain", ".keychain-db"))):
        return "credential or runtime file"
    return ""


if sys.platform == "darwin":
    import ctypes

    _getxattr = ctypes.CDLL(None, use_errno=True).getxattr
    _getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
                          ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
    _getxattr.restype = ctypes.c_ssize_t


def mac_file_skip(path):
    if sys.platform != "darwin":
        return ""
    info = ctypes.create_string_buffer(32)
    for name, buffer, length in ((b"com.apple.FinderInfo", info, 32),
                                 (b"com.apple.ResourceFork", None, 0)):
        actual = _getxattr(os.fsencode(path), name, buffer, length, 0, 1)  # XATTR_NOFOLLOW
        if actual < 0:
            code = ctypes.get_errno()
            if code in {getattr(errno, "ENOATTR", -1), getattr(errno, "ENODATA", -1), errno.ENOTSUP}:
                continue
            raise OSError(code, os.strerror(code), path)
        if name == b"com.apple.FinderInfo" and actual >= 10 and info.raw[8] & 0x80:
            return "Finder alias"
        if name == b"com.apple.ResourceFork" and actual:
            return "resource fork needs a native archive"
    return ""


def inventory(source):
    files, skipped, dirs = {}, {}, []
    walked, total = 0, 0

    def on_error(error):
        raise error

    for base, dirs_here, names in os.walk(source, onerror=on_error, followlinks=False):
        base = Path(base)
        for name in sorted(dirs_here + names):
            walked += 1
            if walked > MAX_ITEMS:
                raise ValueError("packet exceeds 3000 entries; split into smaller folders")
            path = base / name
            relative = path.relative_to(source).as_posix()
            stamp = path.lstat()
            reason = skipped_reason(name)
            if not name.isprintable() or "\\" in name:
                reason = "unsupported filename"
            if not reason and stat.S_ISDIR(stamp.st_mode):
                dirs.append(relative)
                continue
            if not reason and (not stat.S_ISREG(stamp.st_mode) or stamp.st_nlink != 1):
                reason = "link or special file"
            if not reason:
                reason = mac_file_skip(path)
            if not reason and stamp.st_size > MAX_FILE:
                reason = "exceeds 64 MiB"
            if reason:
                skipped[relative] = reason
                if name in dirs_here:
                    dirs_here.remove(name)
                continue
            total += stamp.st_size
            if total > MAX_PACKET:
                raise ValueError("packet exceeds 256 MiB; split into smaller folders")
            files[relative] = (stamp.st_dev, stamp.st_ino, stamp.st_size, stamp.st_mtime_ns)
        dirs_here.sort()
    return files, skipped, sorted(dirs)


def source_file(root_fd, relative):
    """Open each component relative to its physical parent, without following links."""
    parts = Path(relative).parts
    current = os.dup(root_fd)
    try:
        for name in parts[:-1]:
            nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = nxt
        return os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
    finally:
        os.close(current)


def copy_original(root_fd, relative, stamp, target):
    fd = source_file(root_fd, relative)
    digest = hashlib.sha256()
    size = 0
    with os.fdopen(fd, "rb") as src, target.open("xb") as dst:
        os.fchmod(dst.fileno(), 0o600)
        actual = os.fstat(fd)
        if ((actual.st_dev, actual.st_ino, actual.st_size, actual.st_mtime_ns) != stamp
                or not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1):
            raise ValueError("source changed before copying; retry")
        while block := src.read(256 * 1024):
            size += len(block)
            if size > stamp[2]:
                raise ValueError("source grew while copying; retry")
            dst.write(block)
            digest.update(block)
        dst.flush()
        os.fsync(dst.fileno())
        if size != stamp[2] or os.fstat(fd).st_mtime_ns != stamp[3]:
            raise ValueError("source changed while copying; retry")
    return digest.hexdigest()


def verify_revision(folder, project_id, packet_name):
    manifest = json.loads(regular(folder / "manifest.json", MAX_MANIFEST))
    if (manifest.get("schema") != 1 or manifest.get("project") != project_id
            or manifest.get("packet") != packet_name or manifest.get("revision") != folder.name):
        raise ValueError("invalid revision manifest")
    archive = directory(folder, "Originals")
    archived_files, archived_skips, archived_dirs = inventory(archive)
    if (archived_skips or set(archived_files) != set(manifest["files"])
            or archived_dirs != manifest["directories"]):
        raise ValueError("archived tree differs from manifest")
    expected = {}
    for name, row in manifest["files"].items():
        parts = Path(name)
        if parts.is_absolute() or ".." in parts.parts or not parts.parts:
            raise ValueError("invalid filename in manifest")
        parent = directory(folder, "Originals", *parts.parts[:-1])
        if sha(regular(parent / parts.name, MAX_FILE)) != row["sha256"]:
            raise ValueError("archived original differs from manifest: " + name)
        if bool(row.get("text_sha256")) != bool(row.get("text")):
            raise ValueError("incomplete extraction record in manifest")
        if row.get("text_sha256"):
            expected_name = row["sha256"] + "-" + sha(name.encode())[:16] + ".txt"
            if row["text"] != expected_name:
                raise ValueError("invalid extraction filename in manifest")
            text_file = directory(folder, "Text") / row["text"]
            if sha(regular(text_file, 4_000_000)) != row["text_sha256"]:
                raise ValueError("extracted text differs from manifest: " + name)
        expected[name] = row["sha256"]
    return manifest, expected


def build_revision(source, folder, source_id, packet, previous, previous_hashes, previous_folder, retry):
    before = inventory(source)
    files, skipped, directories = before
    originals = directory(folder, "Originals", create=True)
    texts = directory(folder, "Text", create=True)
    for dirname in directories:
        directory(originals, *Path(dirname).parts, create=True)
    rows, reextracted = {}, []
    root_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        for name, signature in sorted(files.items()):
            p = originals / name
            digest = copy_original(root_fd, name, signature, p)
            old = previous["files"].get(name) if previous else None
            if old and digest == old["sha256"] and not (retry and old["status"] != "extracted"):
                if old.get("text"):
                    atomic(texts / old["text"], regular(previous_folder / "Text" / old["text"], 4_000_000))
                rows[name] = old
                continue
            status, method, text, note = extract(p)
            if old and digest == old["sha256"] and old.get("text") and not text:
                atomic(texts / old["text"], regular(previous_folder / "Text" / old["text"], 4_000_000))
                rows[name] = old
                continue
            row = {"sha256": digest, "bytes": signature[2], "status": status, "method": method,
                   "source_id": sha((source_id + "\0" + packet + "\0" + name).encode())}
            if text:
                data = text.encode("utf-8")
                # Equal bytes under two extensions may yield different extractions.
                text_key = digest + "-" + sha(name.encode())[:16] + ".txt"
                atomic(texts / text_key, data)
                row.update(text=text_key, text_sha256=sha(data))
            if note:
                row["note"] = note
            rows[name] = row
            if old and old["sha256"] == digest and old != row:
                reextracted.append(name)
    finally:
        os.close(root_fd)
    if inventory(source) != before:
        raise ValueError("folder changed while being accepted; retry")
    hashes = {name: row["sha256"] for name, row in rows.items()}
    added = sorted(hashes.keys() - previous_hashes.keys())
    changed = sorted(k for k in hashes.keys() & previous_hashes.keys() if hashes[k] != previous_hashes[k])
    removed = sorted(previous_hashes.keys() - hashes.keys())
    revision = f"{int(previous['revision']) + 1 if previous else 1:06d}"
    return {"schema": 1, "project": source_id, "packet": packet, "revision": revision,
            "previous": previous["revision"] if previous else None, "files": rows,
            "directories": directories, "skipped": skipped, "extraction_updated": reextracted,
            "changes": {"added": added, "changed": changed, "removed": removed}}


def intake(args):
    root = args.root
    base, meta = project(root, args.project)
    supplied = args.source.expanduser()
    if supplied.is_symlink() or not supplied.is_dir():
        raise ValueError("provide a physical source folder")
    source = supplied.resolve(strict=True)
    if source.is_relative_to(root) or root.is_relative_to(source):
        raise ValueError("the incoming folder and memory root must be separate")
    packet_name = plain_name(args.packet or source.name)
    packet = directory(base, "Packets", packet_name, create=True)
    with lock(packet):
        revisions = sorted(p.name for p in packet.iterdir() if re.fullmatch(r"[0-9]{6}", p.name))
        if revisions and int(revisions[-1]) >= 999999:
            raise ValueError("packet revision limit reached")
        previous, previous_folder, known = None, None, {}
        if revisions:
            previous_folder = directory(packet, revisions[-1])
            previous, known = verify_revision(previous_folder, args.project, packet_name)
        with tempfile.TemporaryDirectory(dir=packet, prefix=".intake-") as temp:
            stage = directory(Path(temp), "stage", create=True)
            doc = build_revision(source, stage, args.project, packet_name, previous, known, previous_folder,
                                 args.retry_extraction)
            same = (previous is not None and not any(doc["changes"].values())
                    and not doc["extraction_updated"] and doc["skipped"] == previous["skipped"] and doc["directories"] == previous["directories"])
            if same:
                final = packet / previous["revision"]
                doc = previous
            else:
                final = packet / doc["revision"]
                serialized = encode(doc)
                if len(serialized) > MAX_MANIFEST:
                    raise ValueError("packet manifest exceeds budget; split into smaller folders")
                atomic(stage / "manifest.json", serialized)
                atomic(stage / "index.html", packet_index(doc))
                stage.rename(final)
                fsync_dir(packet)
        with lock(base):
            project_index(root, base, meta["title"])
        output(id=args.project, status="existing" if same else "accepted", packet=packet_name,
               revision=doc["revision"], path=str(final), manifest=str(final / "manifest.json"),
               navigator=str(final / "index.html"),
               files=len(doc["files"]), skipped=len(doc["skipped"]),
               needs_review=sum(r["status"] == "needs_review" for r in doc["files"].values()),
               extraction_updated=[] if same else doc["extraction_updated"],
               changes={k: [] for k in doc["changes"]} if same else doc["changes"])


def verify_packet(args):
    base, _ = project(args.root, args.project)
    packet = directory(base, "Packets", plain_name(args.packet))
    with lock(packet):
        versions = sorted(p.name for p in packet.iterdir() if re.fullmatch(r"[0-9]{6}", p.name))
        if not versions:
            raise ValueError("packet has no accepted revisions")
        latest = directory(packet, versions[-1])
        manifest, expected = verify_revision(latest, args.project, args.packet)
        report = {"id": args.project, "packet": args.packet, "revision": latest.name,
                  "archived_files_verified": len(expected), "manifest": str(latest / "manifest.json"),
                  "archived_skips": manifest["skipped"]}
        if args.source:
            folder = args.source.expanduser()
            if not folder.is_dir() or folder.is_symlink():
                raise ValueError("provide a physical input directory")
            folder = folder.resolve(strict=True)
            if folder.is_relative_to(args.root) or args.root.is_relative_to(folder):
                raise ValueError("the incoming folder and memory root must be separate")
            before = inventory(folder)
            files, skips, dirs = before
            actual = {}
            root_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                for name, item in files.items():
                    with os.fdopen(source_file(root_fd, name), "rb") as f:
                        st = os.fstat(f.fileno())
                        if ((st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != item
                                or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
                            raise ValueError("source changed during verification")
                        data = f.read(st.st_size + 1)
                        if len(data) != st.st_size or os.fstat(f.fileno()).st_mtime_ns != item[3]:
                            raise ValueError("source changed during verification")
                        actual[name] = sha(data)
            finally:
                os.close(root_fd)
            if inventory(folder) != before:
                raise ValueError("folder changed during verification")
            matches = actual == expected and dirs == manifest["directories"] and skips == manifest["skipped"]
            report.update(current_matches_manifest=matches, current_skips=skips,
                          added=sorted(actual.keys() - expected.keys()),
                          missing=sorted(expected.keys() - actual.keys()),
                          changed=sorted(k for k in actual.keys() & expected.keys() if actual[k] != expected[k]))
        output(**report)
        if report.get("current_matches_manifest") is False:
            raise ValueError("incoming folder differs from the latest accepted revision")


def project_map(args):
    if bool(args.source) != bool(args.expect):
        raise ValueError("saving a map requires --from and --expect absent|SHA256")
    if args.expect and args.expect != "absent" and not HASH.fullmatch(args.expect):
        raise ValueError("provide absent or the SHA-256 of the map you originally read")
    if args.approve_team and not (args.team and args.source):
        raise ValueError("--approve-team only applies to a team map being saved")
    if args.team and args.source and not args.approve_team:
        raise ValueError("publishing requires explicit --approve-team and reviewed content")

    safe_id(args.project)
    audience = "team" if args.team else "private"
    if not args.source:
        if args.team:
            # A team-only reader has no reason to open the private working project.
            folder = directory(args.root, "Wiki")
            for component in ("Projects", args.project):
                folder = folder / component
                if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
                    raise ValueError("invalid team map path")
        else:
            folder, _ = project(args.root, args.project)
        target = folder / "brief.md"
        try:
            prior = sha(regular(target, MAX_MAP))
        except FileNotFoundError:
            prior = None
        output(id=args.project, status="present" if prior else "absent", audience=audience,
               path=str(target), sha256=prior)
        return

    base, meta = project(args.root, args.project)
    with lock(base):
        folder = next_team_dir(args.root, args.project, create=True) if args.team else base
        target = folder / "brief.md"
        if args.source.resolve() == target:
            raise ValueError("save edits to a separate draft first")
        content = regular(args.source, MAX_MAP)
        text = content.decode("utf-8-sig")
        if not text.strip() or "\0" in text:
            raise ValueError("provide nonempty UTF-8 Markdown")
        new = sha(content)
        try:
            prior = sha(regular(target, MAX_MAP))
        except FileNotFoundError:
            prior = None
        if new == prior:
            status = "existing"
        else:
            if args.expect != (prior or "absent"):
                raise ValueError("map changed; read the latest version and merge both drafts")
            atomic(target, content, require_absent=prior is None)
            if sha(regular(target, MAX_MAP)) != new:
                raise ValueError("map changed during verification")
            status = "saved"
        project_index(args.root, base, meta["title"])
        output(id=args.project, status=status, audience=audience, path=str(target), sha256=new)


def artifact(args):
    base, meta = project(args.root, args.project)
    name = plain_name(args.name)
    if args.team != args.approve_team:
        raise ValueError("a reviewed team artifact needs both --team and --approve-team")
    content = regular(args.source, MAX_FILE)
    digest = sha(content)
    with lock(base):
        if args.team:
            team = next_team_dir(args.root, args.project)
            regular(team / "brief.md", MAX_MAP)
            result_dir = directory(args.root, "TeamResults", args.project, create=True)
        else:
            result_dir = directory(base, "Results", create=True)
        target = result_dir / name
        try:
            existing = regular(target, MAX_FILE)
        except FileNotFoundError:
            existing = None
        if existing is not None and existing != content:
            raise ValueError("a different artifact already uses this filename; choose a new name")
        if existing is None:
            atomic(target, content, require_absent=True)
        if sha(regular(target, MAX_FILE)) != digest:
            raise ValueError("artifact differs on readback")
        project_index(args.root, base, meta["title"])
        output(id=args.project, status="existing" if existing is not None else "saved",
               path=str(target), sha256=digest)


def add_commands(subparsers):
    create = subparsers.add_parser("create-project", help="create a physical, private-by-default working project")
    create.add_argument("--title", required=True)
    create.add_argument("--id", help="optional stable lowercase ASCII ID")
    create.set_defaults(func=create_project)

    ls = subparsers.add_parser("projects", help="list local projects or published team maps")
    ls.add_argument("--team", action="store_true", help="only the approved team Wiki")
    ls.add_argument("--find", help="case-insensitive substring of ID or title")
    ls.set_defaults(func=list_projects)

    packet = subparsers.add_parser("intake", help="preserve a physical folder as a versioned project packet")
    packet.add_argument("--project", required=True)
    packet.add_argument("--from", dest="source", type=Path, required=True)
    packet.add_argument("--packet", help="stable packet name; defaults to the incoming directory name")
    packet.add_argument("--retry-extraction", action="store_true", help="retry partial and unreadable extractions")
    packet.set_defaults(func=intake)

    verification = subparsers.add_parser("verify-packet", help="verify the latest physical packet and optionally compare the input")
    verification.add_argument("--project", required=True)
    verification.add_argument("--packet", required=True)
    verification.add_argument("--from", dest="source", type=Path, help="current incoming folder to compare")
    verification.set_defaults(func=verify_packet)

    mapping = subparsers.add_parser("project-map", help="read a map version or submit a complete, reviewed draft")
    mapping.add_argument("--project", required=True)
    mapping.add_argument("--team", action="store_true")
    mapping.add_argument("--approve-team", action="store_true")
    mapping.add_argument("--from", dest="source", type=Path)
    mapping.add_argument("--expect", help="absent, or the SHA-256 of the version you read")
    mapping.set_defaults(func=project_map)

    deliver = subparsers.add_parser("artifact", help="deliver a physical result; refuse conflicting content")
    deliver.add_argument("--project", required=True)
    deliver.add_argument("--name", required=True)
    deliver.add_argument("--from", dest="source", type=Path, required=True)
    deliver.add_argument("--team", action="store_true")
    deliver.add_argument("--approve-team", action="store_true")
    deliver.set_defaults(func=artifact)
