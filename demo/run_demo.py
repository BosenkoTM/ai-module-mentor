#!/usr/bin/env python3
"""Демонстрация интерфейса без языковой модели.

Открывает проект в веб-интерфейсе OpenCode. Агенты, навыки, права и чтение
материалов настоящие, а реплики берутся из demo/dialog.py: диалог смоделирован.

Запуск из корня проекта: python3 demo/run_demo.py [путь к opencode]
Затем вставляйте в чат реплики студента по порядку (они будут напечатаны).
"""
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dialog import SCENES, STUDENT  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ROLES = {
    "Ты — координатор": "coordinator", "Ты — тьютор": "tutor", "Ты — методист-ревьюер": "reviewer",
    "Ты — составитель тестов": "quiz-maker", "Ты — контролёр": "verifier",
}


def text_of(content):
    return content if isinstance(content, str) else "".join(p.get("text", "") for p in content or [])


def next_step(messages):
    """Возвращает («text», ответ) или (инструмент, аргументы)."""
    system = "\n".join(text_of(m["content"]) for m in messages if m["role"] in ("system", "developer"))
    agent = next((name for mark, name in ROLES.items() if mark in system), None)
    last_user = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
    done = sum(m["role"] == "tool" for m in messages[last_user:])
    request = text_of(messages[last_user]["content"])
    if agent == "coordinator":
        scene = next((s for s, phrase in zip(SCENES, STUDENT) if phrase[:40] in request), None)
        if scene is None:
            return "text", "Это демонстрация: вставьте одну из реплик студента из demo/dialog.py."
        if done < len(scene):
            name = scene[done][0]
            prompt = f"Роль пользователя: студент.\n{request}"
            return "task", {"description": "запрос студента", "subagent_type": name, "prompt": prompt}
        route = " → ".join(["coordinator"] + [step[0] for step in scene])
        return "text", f"{scene[0][3]}\n\nМаршрут: {route}"
    for scene in SCENES:
        for name, skill, files, answer in scene:
            if name == agent:
                calls = [("skill", {"name": skill})] + [("read", {"filePath": str(ROOT / f)}) for f in files]
                return calls[done] if done < len(calls) else ("text", answer)
    return "text", "Парсинг каталога: ошибка, проверка, тест"


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        kind, value = next_step(body["messages"])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        time.sleep(0.9)
        if kind == "text":
            for i in range(0, len(value), 12):
                self.send({"content": value[i:i + 12]})
                time.sleep(0.06)
        else:
            function = {"name": kind, "arguments": json.dumps(value, ensure_ascii=False)}
            self.send({"tool_calls": [{"index": 0, "id": f"call_{os.urandom(4).hex()}",
                                       "type": "function", "function": function}]})
        self.send({}, "stop" if kind == "text" else "tool_calls")
        self.wfile.write(b"data: [DONE]\n\n")

    def send(self, delta, finish=None):
        chunk = {"id": "demo", "object": "chat.completion.chunk", "created": 0, "model": "demo",
                 "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.flush()


def main():
    opencode = sys.argv[1] if len(sys.argv) > 1 else "opencode"
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    Thread(target=server.serve_forever, daemon=True).start()
    config = {"model": "demo/demo", "small_model": "demo/demo", "enabled_providers": ["demo"], "provider": {"demo": {
        "npm": "@ai-sdk/openai-compatible", "name": "Без языковой модели",
        "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "demo"},
        "models": {"demo": {"name": "Смоделированный диалог", "tool_call": True,
                            "limit": {"context": 100000, "output": 8000}}}}}}
    print("Реплики студента по порядку:\n")
    print("\n\n---\n\n".join(STUDENT), flush=True)
    env = {**os.environ, "PWD": str(ROOT), "OPENCODE_CONFIG_CONTENT": json.dumps(config, ensure_ascii=False)}
    command = "serve" if "--no-browser" in sys.argv else "web"
    subprocess.run([opencode, command, "--port", "4097"], cwd=ROOT, env=env)


if __name__ == "__main__":
    main()
