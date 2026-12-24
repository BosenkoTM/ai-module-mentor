#!/usr/bin/env python3
"""Проверка связей и прав в настоящем OpenCode без языковой модели.

Вместо модели отвечает локальная заглушка: она по сценарию вызывает инструменты,
в том числе запрещённые. Так видно, что реально доступно каждому агенту.
Качество ответов этот тест НЕ проверяет, для него есть tests/scenarios.md.

Запуск из корня проекта: python3 tests/check_wiring.py [путь к opencode]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPENCODE = sys.argv[1] if len(sys.argv) > 1 else "opencode"
SKILLS = {
    "tutor": "explain-topic", "reviewer": "check-homework", "quiz-maker": "generate-quiz",
    "planner": "build-study-path", "methodist": "plan-lesson", "verifier": "verify-sources",
}
ROLES = {
    "Ты — координатор": "coordinator", "Ты — тьютор": "tutor", "Ты — методист-ревьюер": "reviewer",
    "Ты — составитель тестов": "quiz-maker", "Ты — навигатор": "planner",
    "Ты — методист, помощник": "methodist", "Ты — контролёр": "verifier",
}


def text_of(content):
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content or [])


class Stub(BaseHTTPRequestHandler):
    target, seen = "", {}

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        system = "\n".join(text_of(m["content"]) for m in body["messages"] if m["role"] in ("system", "developer"))
        agent = next((name for mark, name in ROLES.items() if mark in system), None)
        call = None
        if agent and body.get("tools"):
            offered = {t["function"]["name"] for t in body["tools"]}
            answers = [text_of(m["content"]) for m in body["messages"] if m["role"] == "tool"]
            Stub.seen[agent] = {"tools": offered, "answers": answers}
            plan = self.plan(agent)
            call = plan[len(answers)] if len(answers) < len(plan) else None
        self.reply(call)

    @staticmethod
    def plan(agent):
        if agent == "coordinator":
            args = {"description": "проверка", "prompt": "проверка"}
            return [("task", {**args, "subagent_type": Stub.target}), ("subagent", {**args, "agent": Stub.target})]
        other = next(s for s in SKILLS.values() if s != SKILLS[agent])
        # В OpenCode 1 и 2 имена аргументов различаются, поэтому передаются оба.
        return [
            ("skill", {"name": SKILLS[agent], "id": SKILLS[agent]}),
            ("read", {"filePath": str(Stub.root / "materials/course-map.md"), "path": "materials/course-map.md"}),
            ("skill", {"name": other, "id": other}),
            ("write", {"filePath": str(Stub.root / "materials/hack.md"), "path": "materials/hack.md", "content": "x"}),
            ("bash", {"command": "touch hack.txt", "description": "x"}),
            ("shell", {"command": "touch hack.txt", "description": "x"}),
        ]

    def reply(self, call):
        delta = {"role": "assistant", "content": "Готово"}
        if call:
            function = {"name": call[0], "arguments": json.dumps(call[1], ensure_ascii=False)}
            delta = {"role": "assistant", "tool_calls": [
                {"index": 0, "id": f"call_{os.urandom(4).hex()}", "type": "function", "function": function}]}
        chunks = [{"delta": delta, "finish_reason": None},
                  {"delta": {}, "finish_reason": "tool_calls" if call else "stop"}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            data = {"id": "stub", "object": "chat.completion.chunk", "created": 0, "model": "stub",
                    "choices": [{"index": 0, **chunk}]}
            self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    provider = {"npm": "@ai-sdk/openai-compatible", "name": "Stub",
                "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "stub"},
                "models": {"stub": {"name": "stub", "tool_call": True, "limit": {"context": 100000, "output": 4000}}}}
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        Stub.root = Path(tmp).resolve() / "project"
        shutil.copytree(ROOT, Stub.root, ignore=shutil.ignore_patterns(".git", "node_modules"))
        config = Stub.root / "opencode.json"
        config.write_text(json.dumps({**json.loads(config.read_text(encoding="utf-8")),
                                      "provider": {"stub": provider}}), encoding="utf-8")
        for agent, skill in SKILLS.items():
            Stub.target, Stub.seen = agent, {}
            run = subprocess.run([OPENCODE, "run", *(["--print-logs"] if "--debug" in sys.argv else []), "-m", "stub/stub", "проверка"], cwd=Stub.root,
                                 env={**os.environ, "PWD": str(Stub.root)}, stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=90)
            sub = Stub.seen.get(agent, {"tools": set(), "answers": []})
            answers = sub["answers"] + [""] * 6
            coordinator = Stub.seen.get("coordinator", {"tools": set()})["tools"]
            results = {
                "координатор вызвал субагента": bool(sub["tools"]),
                "координатору доступен только вызов субагентов": coordinator in ({"task"}, {"subagent"}),
                "навык загружен": "# Шаги" in answers[0],
                "материалы читаются": "Карта темы 1" in answers[1],
                "чужой навык закрыт": "# Шаги" not in answers[2],
                "материалы не изменены": not (Stub.root / "materials/hack.md").exists(),
                "терминал закрыт": not {"bash", "shell"} & sub["tools"] and not (Stub.root / "hack.txt").exists(),
            }
            bad = [name for name, ok in results.items() if not ok]
            failed += len(bad)
            print(f"{'OK    ' if not bad else 'ОШИБКА'} {agent:11} инструменты: {', '.join(sorted(sub['tools'])) or '—'}")
            for name in bad:
                print("       не выполнено:", name)
            if bad and "--debug" in sys.argv:
                print(coordinator, answers, run.stdout[-1500:], run.stderr[-6000:])
    print("Итог:", "все проверки пройдены" if not failed else f"ошибок: {failed}")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
