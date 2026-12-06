"""Finder/browser navigation for the owner and handoff for an authorized team."""
import argparse
from datetime import datetime, timezone
from html import escape
from urllib.parse import quote

from . import gbrain, projects
from .workspace import CONTROL

PREFIX = "<!-- shared-folder generated owner index v1 -->"

def link(root, path, text):
    if not path.exists() or path.resolve() != path:
        return ""
    relative = path.relative_to(root).as_posix()
    return f'<a href="{quote(relative)}">{escape(text)}</a>'

def catalogue(root):
    with projects.lock(root / CONTROL):
        output = root / "Open.html"
        if output.is_symlink() or (output.exists() and not output.is_file()):
            raise ValueError("Open.html is occupied; catalogue not updated.")
        if output.exists():
            with output.open("rb") as existing:
                if existing.read(len(PREFIX)) != PREFIX.encode("ascii"):
                    raise ValueError("Open.html is a user file. Choose another name for it to enable the generated catalogue.")
        cards = []
        for folder in sorted((root / "Projects").iterdir()):
            if not projects.ID.fullmatch(folder.name) or not (folder / "project.json").is_file():
                continue
            base, meta = projects.project(root, folder.name)
            choices = [link(root, base / "index.html", "Открыть проект"), link(root, base, "Папка проекта"), link(root, base / "Packets", "Исходные материалы"),
                       link(root, root / "Wiki/Projects" / folder.name / "brief.md", "Командная карта"),
                       link(root, root / "TeamResults" / folder.name, "Результаты команды")]
            cards.append("<tr><td><strong>"+escape(meta["title"])+"</strong><br><code>"+escape(folder.name)+
                         "</code></td><td>"+" · ".join(c for c in choices if c)+"</td></tr>")
        sections = " · ".join(filter(None, (link(root, root / name, label) for name, label in
                                (("Wiki","Wiki"), ("Agents","Память агентов"), ("Imported projects","Прежние проекты")))))
        table = ("<table><thead><tr><th>Проект и ID</th><th>Файлы</th></tr></thead><tbody>" + "".join(cards)
                 + "</tbody></table>" if cards else "<p>Здесь появятся проекты. Попросите агента создать проект из папки.</p>")
        html = PREFIX + """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Общая папка · Проекты</title><style>html{color-scheme:light dark}body{font:17px/1.5 system-ui,sans-serif;max-width:58rem;margin:auto;padding:4vw}h1{letter-spacing:-.04em;font-size:clamp(2.3rem,6vw,4rem);margin-bottom:0}a{color:inherit;text-underline-offset:.2em}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:1rem .5rem;border-bottom:1px solid #8888}code,small{font-size:.8em}nav{margin:1.8rem 0}small{opacity:.8}</style>
<main><h1>Общая папка</h1><p>Каталог владельца</p><nav>""" + sections + "</nav>" + table + "<p><small>" + escape(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")) + "</small></p></main></html>\n"
        projects.atomic(output, html.encode("utf-8"))
    return {"status": "generated", "file": str(output), "projects": len(cards)}

def handoff(args):
    folder = projects.next_team_dir(args.root, args.project)
    file = folder / "brief.md"
    data = projects.regular(file, projects.MAX_MAP)
    sha = projects.sha(data)
    state = "local-original"
    if args.verified:
        receipt = gbrain.run(argparse.Namespace(root=args.root, gbrain_action="verify", project=args.project))
        if receipt["sha256"] != sha:
            raise ValueError("The map changed while its registered version was being verified. Retry.")
        state = "gbrain-verified"
    return {"project": args.project, "source": str(file), "sha256": sha,
            "state": state, "map": data.decode("utf-8-sig")}

def add_commands(sub):
    cmd = sub.add_parser("catalogue", help="Regenerate the private offline Open.html index")
    cmd.set_defaults(func=lambda a: catalogue(a.root))
    cmd = sub.add_parser("handoff", help="Read the approved team map and its physical source")
    cmd.add_argument("project")
    mode = cmd.add_mutually_exclusive_group()
    mode.add_argument("--verified", action="store_true", dest="verified", default=True,
                      help="Verify the physical brief against GBrain (default)")
    mode.add_argument("--files-only", action="store_false", dest="verified",
                      help="Explicit unverified inspection for rehearsal or recovery only")
    cmd.set_defaults(func=handoff)
