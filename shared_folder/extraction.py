"""Local, bounded text extraction. The immutable original is always authoritative."""
import codecs
import csv
import io
import os
import shutil
import subprocess
import tempfile
import zipfile
import zlib
from email import policy
from email.parser import BytesParser
from pathlib import Path
from xml.etree import ElementTree


MAX_TEXT = 256_000
MAX_XML = 4_000_000
TEXT_TYPES = {".md", ".txt", ".rst", ".json", ".log", ".yaml", ".yml"}


class OfficeTree(ElementTree.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("unsupported document type declaration in Office XML")


def office_text(path):
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > 3_000:
            raise ValueError("too many package entries")
        members = {i.filename: i for i in archive.infolist()}
        if len(members) != len(archive.infolist()):
            raise ValueError("ambiguous duplicate entries in Office document")
        if path.suffix.lower() == ".docx":
            names = ["word/document.xml"]
        else:
            sheets = sorted(n for n in members if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not sheets:
                raise ValueError("no readable worksheet")
            names = (["xl/sharedStrings.xml"] if "xl/sharedStrings.xml" in members else []) + sheets
        if sum(members[n].file_size for n in names) > MAX_XML:
            raise ValueError("document exceeds extraction budget")
        strings, pages = [], []
        for name in names:
            raw = archive.read(name)
            page = ElementTree.fromstring(raw, parser=ElementTree.XMLParser(target=OfficeTree()))
            if name.startswith("word/"):
                return "\n".join("".join(x.text or "" for x in p.findall(".//{*}t"))
                                 for p in page.findall(".//{*}p"))
            if name == "xl/sharedStrings.xml":
                strings = ["".join(x.text or "" for x in i.findall(".//{*}t")) for i in page.findall(".//{*}si")]
                continue
            pages.append(name.rsplit("/", 1)[-1])
            for row in page.findall(".//{*}row"):
                cells = []
                for cell in row.findall("{*}c"):
                    value = cell.findtext("{*}v", default="")
                    if cell.get("t") == "s":
                        value = strings[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = "".join(x.text or "" for x in cell.findall(".//{*}t"))
                    cells.append(cell.get("r", "?") + "=" + value)
                pages.append("\t".join(cells))
        return "\n".join(pages)


def native_text(executable, arguments):
    """Run optional local helpers with bounded output, runtime and no inherited stdin."""
    binary = shutil.which(executable)
    if not binary:
        raise ValueError(executable + " unavailable")
    with tempfile.TemporaryFile() as output:
        import resource

        def limits():
            resource.setrlimit(resource.RLIMIT_FSIZE, (8_388_608, 8_388_608))
            resource.setrlimit(resource.RLIMIT_CPU, (18, 19))

        run = subprocess.run([binary, *arguments], stdin=subprocess.DEVNULL,
                             stdout=output, stderr=subprocess.DEVNULL, timeout=22,
                             preexec_fn=limits)
        if run.returncode:
            raise ValueError(executable + " could not extract text")
        output.seek(0)
        return output.read(1_048_576).decode("utf-8", errors="replace")


def scanned_pdf(path):
    if not shutil.which("pdftoppm") or not shutil.which("tesseract"):
        raise ValueError("scanned PDF needs pdftoppm and tesseract or manual inspection")
    pages = []
    with tempfile.TemporaryDirectory(prefix="packet-ocr-") as tmp:
        prefix = Path(tmp) / "page"
        img = prefix.with_suffix(".png")
        for page in range(1, 5):
            img.unlink(missing_ok=True)
            try:
                native_text("pdftoppm", ["-f", str(page), "-l", str(page), "-singlefile", "-png",
                                         "-scale-to", "1500", str(path), str(prefix)])
            except ValueError:
                if pages:
                    break
                raise
            if not img.is_file():
                break
            words = native_text("tesseract", [str(img), "stdout", "-l",
                                              os.environ.get("SHARED_FOLDER_OCR_LANG", "eng")])
            if words.strip():
                pages.append(f"[page {page}] " + words)
    return "\n".join(pages)


def extract(path):
    """Return (status, method, plain text, note). Unreadable formats remain originals."""
    extension = path.suffix.lower()
    method = extension.lstrip(".") or "binary"
    note = ""
    try:
        if extension in TEXT_TYPES or extension in {".csv", ".tsv"}:
            with path.open("rb") as stream:
                raw = stream.read(MAX_TEXT * 4 + 4)
            truncated = path.stat().st_size > len(raw)
            decoder = codecs.getincrementaldecoder("utf-8-sig")()
            text = decoder.decode(raw, final=not truncated)
            if truncated:
                note = "input excerpt; inspect original"
            if "\0" in text:
                raise ValueError("binary or unsupported encoding")
            if extension in {".csv", ".tsv"}:
                delimiter = "\t" if extension == ".tsv" else ","
                text = "\n".join("\t".join(row) for row in csv.reader(io.StringIO(text), delimiter=delimiter))
        elif extension in {".docx", ".xlsx"}:
            text = office_text(path)
            note = "text and stored values only; verify layout and formulas in the original"
        elif extension == ".eml":
            if path.stat().st_size > MAX_XML:
                raise ValueError("message exceeds extraction budget")
            msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
            body = msg.get_body(preferencelist=("plain",))
            if not body:
                raise ValueError("no plain-text body; inspect message and attachments")
            text = "Subject: " + str(msg.get("subject", "")) + "\n\n" + body.get_content()
            note = "plain-text body only; inspect attachments separately"
        elif extension == ".pdf":
            method = "pdftotext"
            text = native_text(method, ["-f", "1", "-l", "80", "-layout", "-enc", "UTF-8", str(path), "-"])
            note = "up to 80 pages; inspect original for scans, tables and later pages"
            if not text.replace("\f", "").strip():
                method = "pdf-ocr"
                text = scanned_pdf(path)
                note = "OCR of up to four pages; inspect all pages in the original"
        elif extension in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}:
            method = "tesseract"
            text = native_text(method, [str(path), "stdout", "-l", os.environ.get("SHARED_FOLDER_OCR_LANG", "eng")])
            note = "OCR is approximate; confirm numbers and names from the original"
        else:
            return "needs_review", method, "", "unsupported format; original preserved"
        if not text.strip():
            return "needs_review", method, "", "no readable text; inspect original"
        if len(text) > MAX_TEXT:
            return "partial", method, text[:MAX_TEXT], "extraction clipped at text budget; inspect original"
        return ("partial" if note else "extracted"), method, text, note
    except (OSError, ValueError, UnicodeError, LookupError, TypeError, csv.Error, EOFError, zlib.error,
            RecursionError, zipfile.BadZipFile, ElementTree.ParseError, RuntimeError,
            subprocess.SubprocessError) as error:
        # Do not put raw document fragments or absolute local paths into the receipt.
        reason = str(error) if isinstance(error, ValueError) and not isinstance(error, UnicodeError) else type(error).__name__
        if len(reason) > 100 or "/" in reason or "\n" in reason:
            reason = type(error).__name__
        return "needs_review", method, "", reason
