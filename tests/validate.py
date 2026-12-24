#!/usr/bin/env python3
"""Проверка структуры проекта без сторонних библиотек.

Запуск из корня проекта: python3 tests/validate.py
Проверяет то, что можно проверить без языковой модели: файлы, имена,
права агентов, связи «координатор → субагент → навык», метки разделов.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
errors, passed = [], 0


def check(ok, text):
    global passed
    if ok:
        passed += 1
    else:
        errors.append(text)


def split(path):
    match = re.match(r"---\n(.*?)\n---\n(.*)", path.read_text(encoding="utf-8"), re.S)
    return match.groups() if match else ("", "")


def value(head, key):
    match = re.search(rf"^{key}:\s*(.+)$", head, re.M)
    return match.group(1).strip().strip('"') if match else ""


def block(head, key):
    """Правила «имя: действие» во вложенном блоке permission.<key>."""
    match = re.search(rf"^  {key}:\n((?:    .+\n?)+)", head, re.M)
    return dict(re.findall(r'^    "?([^":]+)"?:\s*(\w+)', match.group(1), re.M)) if match else {}


for name in ("README.md", "AGENTS.md", "opencode.json"):
    check((ROOT / name).is_file(), f"нет файла {name}")

agents = {p.stem: split(p) for p in (ROOT / ".opencode/agents").glob("*.md")}
skills = {p.name: p / "SKILL.md" for p in (ROOT / ".opencode/skills").iterdir() if p.is_dir()}

for name, path in skills.items():
    check(path.is_file(), f"навык {name}: нет SKILL.md")
    head, body = split(path)
    check(value(head, "name") == name, f"навык {name}: поле name не совпадает с папкой")
    check(bool(value(head, "description")), f"навык {name}: нет description")
    for ref in re.findall(r"`(references/[\w.-]+)`", body):
        check((path.parent / ref).is_file(), f"навык {name}: нет файла {ref}")

primary = [n for n, (head, _) in agents.items() if value(head, "mode") == "primary"]
check(primary == ["coordinator"], "основной агент должен быть один: coordinator")
default = json.loads((ROOT / "opencode.json").read_text(encoding="utf-8")).get("default_agent")
check(default == "coordinator", "opencode.json: default_agent не coordinator")

for name, (head, body) in agents.items():
    check(bool(value(head, "description")), f"агент {name}: нет description")
    check(re.search(r'^  "\*": deny$', head, re.M), f"агент {name}: нет общего запрета")
    for tool in ("bash", "webfetch"):
        check(re.search(rf"^  {tool}: deny$", head, re.M), f"агент {name}: {tool} не запрещён")
    if name == "methodist":
        check(block(head, "edit") == {"*": "deny", "output/*.md": "ask"}, "методист: лишние права на запись")
    else:
        check(re.search(r"^  edit: deny$", head, re.M), f"агент {name}: edit не запрещён")
    if name == "coordinator":
        allowed = {k for k, v in block(head, "task").items() if v == "allow"}
        check(allowed == set(agents) - {"coordinator"}, "координатор: список субагентов не совпадает с файлами")
    else:
        check(re.search(r"^  task: deny$", head, re.M), f"агент {name}: может запускать субагентов")
        allowed = {k for k, v in block(head, "skill").items() if v == "allow"}
        check(len(allowed) == 1 and allowed <= set(skills), f"агент {name}: должен быть ровно один навык")
        check(all(f"`{s}`" in body for s in allowed), f"агент {name}: навык не назван в промпте")

labels = set()
for path in (ROOT / "materials").glob("0*.md"):
    labels |= set(re.findall(r"^## ([ЛПР]\d\.\d)\.", path.read_text(encoding="utf-8"), re.M))
for path in ROOT.rglob("*.md"):
    if "tests" in path.parts:
        continue
    for label in re.findall(r"\[([ЛПР]\d\.\d)\]", path.read_text(encoding="utf-8")):
        check(label in labels, f"{path.relative_to(ROOT)}: нет раздела {label}")

course_map = (ROOT / "materials/course-map.md").read_text(encoding="utf-8")
for name in re.findall(r"`([\w-]+\.md)`", course_map):
    check((ROOT / "materials" / name).is_file(), f"карта курса: нет файла {name}")

print(f"Проверок пройдено: {passed}, ошибок: {len(errors)}")
for text in errors:
    print(" -", text)
sys.exit(bool(errors))
