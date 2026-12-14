#!/usr/bin/env python3
"""Rangement — interface graphique (s'ouvre dans votre navigateur).

Le serveur n'écoute que sur 127.0.0.1 : il est inaccessible depuis
d'autres ordinateurs. Fermez la fenêtre du Terminal pour quitter.
"""

from __future__ import annotations

import json
import plistlib
import secrets
import shlex
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organizer  # noqa: E402

HERE = Path(__file__).resolve().parent
TOKEN = secrets.token_urlsafe(16)  # empêche d'autres sites d'appeler l'API
LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"
AUTO_LABEL = "fr.rangement.auto"
IDLE_TIMEOUT = 600  # s sans nouvelles de la page → l'app se ferme toute seule
_last_seen = time.time()


def pick_folder() -> str | None:
    """Ouvre le sélecteur de dossier natif de macOS."""
    script = ('POSIX path of (choose folder with prompt '
              '"Quel dossier voulez-vous ranger ?")')
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True,
                             text=True, timeout=600)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    path = out.stdout.strip()
    return path or None


def quick_folders() -> list[dict]:
    home = Path.home()
    names = [("Téléchargements", "Downloads"), ("Bureau", "Desktop"),
             ("Documents", "Documents")]
    return [{"label": label, "path": str(home / d)}
            for label, d in names if (home / d).is_dir()]


AUTO_SCRIPT = organizer.APP_DIR / "auto.command"
AUTO_FOLDER = organizer.APP_DIR / "auto_folder.txt"


def auto_status() -> dict:
    plist = LAUNCH_AGENTS / f"{AUTO_LABEL}.plist"
    if not plist.exists():
        return {"enabled": False}
    try:
        folder = AUTO_FOLDER.read_text(encoding="utf-8")
    except OSError:
        folder = "?"
    return {"enabled": True, "folder": folder}


def set_auto(folder: str | None) -> dict:
    """Active (folder) ou désactive (None) le rangement quotidien à 18 h.

    La tâche ouvre le Terminal (qui a l'accès aux dossiers) en arrière-plan
    pour lancer le rangement, puis le Terminal affiche le résultat.
    """
    plist = LAUNCH_AGENTS / f"{AUTO_LABEL}.plist"
    subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
    if folder is None:
        plist.unlink(missing_ok=True)
        return auto_status()
    organizer.build_plan(folder)  # valide le dossier (lève une erreur sinon)
    organizer.APP_DIR.mkdir(parents=True, exist_ok=True)
    log = organizer.APP_DIR / "auto.log"
    AUTO_SCRIPT.write_text(
        "#!/bin/bash\n"
        "echo \"🗂️  Rangement automatique\"\n"
        f"/usr/bin/python3 {shlex.quote(str(HERE / 'organizer.py'))} "
        f"{shlex.quote(folder)} --apply 2>&1 | tee -a {shlex.quote(str(log))}\n",
        encoding="utf-8")
    AUTO_SCRIPT.chmod(0o755)
    AUTO_FOLDER.write_text(folder, encoding="utf-8")
    LAUNCH_AGENTS.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": AUTO_LABEL,
        "ProgramArguments": ["/usr/bin/open", "-g", "-a", "Terminal",
                             str(AUTO_SCRIPT)],
        "StartCalendarInterval": {"Hour": 18, "Minute": 0},
    }))
    subprocess.run(["launchctl", "load", str(plist)], capture_output=True)
    return auto_status()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):  # silencieux
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode(),
                   "application/json; charset=utf-8")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            html = (HERE / "ui.html").read_text(encoding="utf-8")
            html = html.replace("__TOKEN__", TOKEN)
            self._send(200, html.encode(), "text/html; charset=utf-8")
        else:
            self._send(404, b"", "text/plain")

    def do_POST(self):
        global _last_seen
        _last_seen = time.time()
        if self.headers.get("X-Token") != TOKEN:
            return self._json({"error": "accès refusé"}, 403)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "requête invalide"}, 400)
        try:
            self._json(self._route(self.path, body))
        except PermissionError as exc:
            self._json({"error": (
                f"macOS refuse l'accès à « {Path(exc.filename or '').name or 'ce dossier'} ». "
                "Ouvrez Réglages Système → Confidentialité et sécurité → "
                "Accès complet au disque, activez Terminal, puis relancez "
                "Rangement.")}, 400)
        except Exception as exc:  # affiché proprement dans l'interface
            self._json({"error": str(exc)}, 400)

    def _route(self, path: str, b: dict):
        if path == "/api/ping":
            return {}
        if path == "/api/init":
            return {"quick": quick_folders(), "auto": auto_status()}
        if path == "/api/pick":
            return {"path": pick_folder()}
        if path == "/api/plan":
            plan = organizer.build_plan(
                b["folder"], date_mode=b.get("dates", "none"),
                find_duplicates=b.get("duplicates", True),
                use_ai=b.get("ai", False),
                ai_model=b.get("model") or "llama3.2")
            return plan.to_dict()
        if path == "/api/apply":
            return organizer.apply_plan(b["plan"])
        if path == "/api/history":
            return {"items": organizer.list_history()}
        if path == "/api/undo":
            return organizer.undo(b.get("id"))
        if path == "/api/reveal":
            subprocess.run(["open", b["path"]], check=False)
            return {}
        if path == "/api/auto":
            return set_auto(b.get("folder"))
        raise ValueError("action inconnue")


PORT_FILE = organizer.APP_DIR / "port"


def _already_running() -> str | None:
    """Si Rangement tourne déjà, renvoie son adresse."""
    try:
        port = int(PORT_FILE.read_text())
        url = f"http://127.0.0.1:{port}/"
        with urllib.request.urlopen(url, timeout=2) as r:
            if b"Rangement" in r.read(2000):
                return url
    except (OSError, ValueError):
        pass
    return None


def main() -> None:
    if url := _already_running():
        webbrowser.open(url)
        return
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{server.server_port}/"
    organizer.APP_DIR.mkdir(parents=True, exist_ok=True)
    PORT_FILE.write_text(str(server.server_port))
    print(f"Rangement est ouvert dans votre navigateur : {url}")
    print("Fermez cette fenêtre (ou Ctrl+C) pour quitter.")
    threading.Timer(0.5, webbrowser.open, args=(url,)).start()

    def watchdog():
        while time.time() - _last_seen < IDLE_TIMEOUT:
            time.sleep(10)
        server.shutdown()

    threading.Thread(target=watchdog, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
