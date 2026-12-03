"""Generate a two-profile Hermes layout and two editions of a fictional project."""
import argparse
from pathlib import Path
import os

def pdf(text):
    # A small valid one-page PDF with only synthetic text, no metadata or images.
    content = f"BT /F1 12 Tf 45 740 Td ({text}) Tj ET".encode("ascii")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream"]
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(data)

def generate(base):
    base.mkdir(mode=0o700, parents=True, exist_ok=False)
    examples = {
        "old-hermes/memories/MEMORY.md": "The workshop meets on Tuesday.",
        "old-hermes/memories/USER.md": "The owner likes short handovers.",
        "old-hermes/profiles/studio/memories/MEMORY.md": "The studio uses blue labels.",
        "old-wiki/index.md": "# Workshop wiki\n\n[Delivery](delivery.md)\n",
        "old-wiki/delivery.md": "# Delivery\n\nThe distribution desk opens at noon.\n",
    }
    for name, text in examples.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    terms = pdf("Sample kit. Approval of artwork does not place an order.")
    for edition, note in [("first", "Please send a sample kit for review."),
                          ("second", "Sample approved. Please quote 36 kits; order not yet placed.")]:
        folder = base / edition / "Workshop"
        folder.mkdir(parents=True)
        (folder / "terms.pdf").write_bytes(terms)
        (folder / "prices.csv").write_text("item,unit_price,currency\nsample kit,12,USD\n", encoding="utf-8")
        (folder / "letter.eml").write_text("From: partner@example.invalid\nTo: studio@example.invalid\n"
                                         "Subject: Sample kits\nContent-Type: text/plain; charset=utf-8\n\n"
                                         + note + "\n", encoding="utf-8")
    return base

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New path outside the downloaded repository")
    args = parser.parse_args()
    os.umask(0o077)
    print(generate(args.directory.expanduser()))
