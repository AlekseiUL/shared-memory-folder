"""Root identity and local coordination. Each workspace belongs to its owner."""
from contextlib import contextmanager
from importlib.resources import files
import fcntl
import json
import os
from pathlib import Path
import stat

FORMAT = "shared-memory-folder/1"
CONTROL = ".shared-folder"
MARKER = "workspace.json"

AGENT_GUIDE = """# Общая память — вход агенту

1. Первый запуск или ошибка? Открой [настройку](Wiki/Team/setup.md). Помоги владельцу устранить причину. Папка без GBrain — ещё не работающая командная память.
2. Есть ID — вызови `handoff ID`. Есть только описание — `gbrain search СЛОВА`, затем `handoff ID` у подходящего проекта. Команды относятся к `shared-folder --root <эта папка>`. Проверь `state: gbrain-verified`.
3. Прочти нужный раздел возвращённой Wiki-карты и разрешённый оригинал нужной редакции. Если оригинал недоступен, не угадывай и не расширяй доступ.
4. Есть право записи и принятое решение? [Обнови решение](Wiki/Team/decisions.md), зарегистрируй карту в GBrain, перечитай её, затем [передай работу](Wiki/Team/handoff.md).

По задаче: [роли и границы](Wiki/Team/roles.md) · [как устроена память и пример Workshop](Wiki/Team/workflow.md). Не открывай всю Wiki, профили, историю чатов и секреты. Человеку доступно оглавление Open.html.
"""

def init_workspace(root):
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        validate(root)
        return {"status": "existing", "root": str(root)}
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise ValueError("Choose a new path or restrict the empty destination to its owner (0700).")
    control = root / CONTROL
    control.mkdir(mode=0o700)
    for name in ("Wiki", "Projects", "Agents"):
        (root / name).mkdir(mode=0o700)
    team = root / "Wiki" / "Team"
    team.mkdir(mode=0o700)
    templates = files("shared_folder").joinpath("templates")
    for name in ("roles.md", "decisions.md", "handoff.md", "setup.md", "workflow.md"):
        (team / name).write_bytes(templates.joinpath(name).read_bytes())
    (root / "AGENTS.md").write_text(AGENT_GUIDE, encoding="utf-8")
    (control / MARKER).write_text(json.dumps({"format": FORMAT}) + "\n", encoding="utf-8")
    return {"status": "initialized", "root": str(root)}

def validate(root):
    control = root / CONTROL
    marker = control / MARKER
    if root != root.resolve() or not root.is_dir() or root.stat().st_uid != os.getuid():
        raise ValueError("Use an owner-controlled physical workspace root.")
    if control.is_symlink() or marker.is_symlink() or not marker.is_file():
        raise ValueError("This is not an initialized workspace. Choose a new empty path and run init.")
    if json.loads(marker.read_text(encoding="utf-8")).get("format") != FORMAT:
        raise ValueError("Unsupported workspace format.")
    if root.stat().st_mode & 0o022 or control.stat().st_mode & 0o077:
        raise ValueError("Workspace or internal state is writable by other accounts.")
    for name in ("Wiki", "Projects", "Agents"):
        child = root / name
        if child.is_symlink() or not child.is_dir():
            raise ValueError(f"Expected a physical directory: {name}")

@contextmanager
def operation(root, exclusive=False):
    path = root / CONTROL / "operation.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Invalid operation lock.")
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)
