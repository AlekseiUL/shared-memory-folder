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

AGENT_GUIDE = """# Working in this memory / Работа в этой памяти

For an owner opening this folder, Open.html is the offline catalogue.
Start in the root opened by the owner. Use the installed shared-folder CLI with
--root pointing here. Keep original documents and private memory local.
Read Wiki/Projects/<id>/brief.md for an approved team project. Check its sources
and revision before acting. Projects contains private originals and audit data.
Open only the scope granted by the owner. Filesystem permissions must enforce
that scope for untrusted processes sharing a machine.

По задаче выберите одну страницу, а не всю Wiki:
- Кто что делает и что ему разрешено: [роли](Wiki/Team/roles.md).
- Что принято и что заменено: [изменение решения](Wiki/Team/decisions.md).
- Как продолжить без переписки: [передача работы](Wiki/Team/handoff.md).

Новая задача начинается с цели, названия проекта и аудитории. Сначала найди
существующий ID. Прими материалы, сверь опись и прочти разрешённые источники.
В карте укажи цель, решение, основание и следующий шаг. Сохраняй правку с
контрольной суммой исходной версии. Для команды нужно согласие на публикацию
карты; затем зарегистрируй её в подключённом GBrain и отдельно сверь источник.
Найди ID через projects --team --find. Для проверенной передачи используй handoff ID --verified.
Исходники материалов доступны по описи проекта в пределах выданных прав.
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
    for name in ("roles.md", "decisions.md", "handoff.md"):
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
