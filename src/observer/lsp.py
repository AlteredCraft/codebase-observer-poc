"""Minimal LSP client over stdio, enough to ask pyright for call hierarchies."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


class LspError(RuntimeError):
    pass


class LspClient:
    def __init__(self, command: list[str], root: Path, extra_paths: list[Path]) -> None:
        self._root = root
        self._extra_paths = [str(path) for path in extra_paths]
        self._next_id = 0
        self._proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        self.request(
            "initialize",
            {
                "processId": None,
                "rootUri": root.as_uri(),
                "workspaceFolders": [{"uri": root.as_uri(), "name": root.name}],
                "capabilities": {
                    "workspace": {"configuration": True, "workspaceFolders": True},
                    "textDocument": {"callHierarchy": {"dynamicRegistration": False}},
                },
            },
        )
        self.notify("initialized", {})

    def _write(self, message: dict[str, Any]) -> None:
        body = json.dumps({"jsonrpc": "2.0", **message}).encode()
        assert self._proc.stdin is not None
        self._proc.stdin.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        self._proc.stdin.flush()

    def _read(self) -> dict[str, Any]:
        assert self._proc.stdout is not None
        length = 0
        while True:
            line = self._proc.stdout.readline()
            if not line:
                raise LspError("language server closed the connection")
            if line == b"\r\n":
                break
            name, _, value = line.decode().partition(":")
            if name.lower() == "content-length":
                length = int(value)
        return json.loads(self._proc.stdout.read(length))

    def _configuration(self, items: list[dict[str, Any]]) -> list[Any]:
        answers: list[Any] = []
        for item in items:
            section = item.get("section", "")
            if section == "python":
                answers.append({"pythonPath": sys.executable})
            elif section.endswith(".analysis"):
                answers.append({"extraPaths": self._extra_paths})
            else:
                answers.append(None)
        return answers

    def _answer_server_request(self, message: dict[str, Any]) -> None:
        result: Any = None
        if message["method"] == "workspace/configuration":
            result = self._configuration(message["params"]["items"])
        self._write({"id": message["id"], "result": result})

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._write({"method": method, "params": params})

    def request(self, method: str, params: dict[str, Any]) -> Any:
        self._next_id += 1
        request_id = self._next_id
        self._write({"id": request_id, "method": method, "params": params})
        while True:
            message = self._read()
            if "method" in message:
                if "id" in message:
                    self._answer_server_request(message)
                continue
            if message.get("id") == request_id:
                if "error" in message:
                    raise LspError(f"{method}: {message['error']}")
                return message.get("result")

    def open(self, path: Path) -> None:
        self.notify(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": path.as_uri(),
                    "languageId": "python",
                    "version": 1,
                    "text": path.read_text(),
                }
            },
        )

    def outgoing_calls(self, path: Path, line: int, character: int) -> list[dict[str, Any]]:
        """Callees of the function whose name sits at (line, character), zero-based."""
        items = self.request(
            "textDocument/prepareCallHierarchy",
            {"textDocument": {"uri": path.as_uri()}, "position": {"line": line, "character": character}},
        )
        calls: list[dict[str, Any]] = []
        for item in items or []:
            calls.extend(self.request("callHierarchy/outgoingCalls", {"item": item}) or [])
        return calls

    def close(self) -> None:
        try:
            self.request("shutdown", {})
            self.notify("exit", {})
        except (LspError, OSError):
            pass
        finally:
            self._proc.terminate()
            self._proc.wait(timeout=10)

    def __enter__(self) -> "LspClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
