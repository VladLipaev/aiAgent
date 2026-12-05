"""Работа с файлами и командами ОС в рабочем каталоге."""
import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


class Workspace:
    def __init__(self, root, shell_runner=None):
        self.root = Path(root).resolve(strict=True)
        self.shell_runner = shell_runner
        self.reviewed = {}

    def path(self, path):
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError(f"Путь выходит за пределы рабочего каталога: {path}")
        return target

    def read(self, path, start=1):
        if start < 1:
            raise ValueError("Номер начальной строки (start) должен быть больше нуля")
        with self.path(path).open(encoding="utf-8") as stream:
            from itertools import islice
            return "".join(islice(stream, start - 1, start + 199))[:12000]

    def tree(self, path=".", depth=3):
        rows = []

        def visit(directory, level):
            for entry in sorted(directory.iterdir(), key=lambda p: p.name):
                if entry.name in {".git", "__pycache__", ".venv"}:
                    continue
                if len(rows) >= 300:
                    return
                rows.append("  " * level + entry.name)
                if entry.is_dir() and not entry.is_symlink() and level + 1 < depth:
                    visit(entry, level + 1)
        if not 1 <= depth <= 8:
            raise ValueError("Глубина дерева (depth) должна быть от 1 до 8")
        visit(self.path(path), 0)
        return "\n".join(rows)

    def rules(self, path):
        target = self.path(path)
        directory = target if target.is_dir() else target.parent
        parts = directory.relative_to(self.root).parts
        rules = []
        for i in range(len(parts) + 1):
            rule = self.path(Path(*parts[:i]) / "AGENTS.md")
            if rule.is_file():
                rules.append(f"[{rule.relative_to(self.root)}]\n{rule.read_text(encoding='utf-8')}")
        return "\n".join(rules)

    def instructions(self, path):
        rules = self.rules(path)
        if len(rules) > 8000:
            raise ValueError("Объём инструкций для этого пути превышает 8000 символов")
        self.reviewed[self.path(path)] = rules
        return rules or "(инструкций нет)"

    def edit(self, path, old, new):
        target = self.path(path)
        if self.reviewed.get(target) != self.rules(path):
            raise ValueError("Перед изменением файла вызови instructions для этого пути")
        if old:
            data = target.read_bytes().decode("utf-8")
            if data.count(old) != 1:
                raise ValueError("Исходный фрагмент (old) должен встречаться в файле ровно один раз")
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
                temp = Path(tmp.name)
            try:
                temp.write_bytes(data.replace(old, new, 1).encode("utf-8"))
                shutil.copymode(target, temp)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        else:
            with target.open("x", encoding="utf-8", newline="") as stream:
                stream.write(new)
        return "Файл сохранён: " + str(target.relative_to(self.root))

    def skills(self):
        result = {}
        for file in sorted(self.root.glob(".agents/skills/*/SKILL.md")):
            body = self.path(file).read_text(encoding="utf-8")
            lines = body.splitlines()
            if lines[:1] != ["---"] or "---" not in lines[1:]:
                raise ValueError(f"Некорректный заголовок YAML в файле {file}")
            fields = {}
            header = lines[1:lines.index("---", 1)]
            for index, line in enumerate(header):
                key, sep, value = line.partition(":")
                if not sep or key not in ("name", "description"):
                    continue
                value = value.strip()
                if value in ("|", "|-", ">", ">-"):
                    block = []
                    for item in header[index + 1:]:
                        if item and not item.startswith(" "):
                            break
                        block.append(item.strip())
                    value = (" " if value.startswith(">") else "\n").join(block)
                fields[key] = value.strip().strip("\"'")
            name = fields.get("name", "")
            if (name != file.parent.name or len(name) > 64 or
                    not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or
                    not 1 <= len(fields.get("description", "")) <= 1024):
                raise ValueError(f"Некорректное имя или описание навыка в файле {file}")
            result[name] = fields["description"]
        return result

    def load_skill(self, name):
        if name not in self.skills():
            raise ValueError("Навык не найден")
        return self.path(f".agents/skills/{name}/SKILL.md").read_text(encoding="utf-8")

    def shell(self, command):
        if self.shell_runner is None:
            raise ValueError("Выполнение команд оболочки отключено")
        return self.shell_runner(command, self.root)


def local_shell(command, root):
    if platform.system() == "Windows":
        pwsh = shutil.which("pwsh")
        if not pwsh:
            raise ValueError("Установи PowerShell версии 7 или выше (pwsh)")
        args = [pwsh, "-NoProfile", "-NonInteractive", "-Command",
                "if ($PSVersionTable.PSVersion.Major -lt 7) { exit 125 }; " + command]
    else:
        args = ["/bin/sh", "-c", command]
    result = subprocess.run(args, cwd=root, capture_output=True, timeout=30)
    output = (result.stdout + result.stderr)[:12000].decode("utf-8", "replace")
    return f"exit_code={result.returncode}\n{output}"
