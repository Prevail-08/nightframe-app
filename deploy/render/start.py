"""Run the existing app behind a local proxy and Render's managed HTTPS ingress."""

import os
import re
import secrets
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

ROOT = Path(__file__).resolve().parents[2]


def main():
    host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")
    if not re.fullmatch(r"[a-z0-9-]+\.onrender\.com", host):
        raise SystemExit("Render must supply its public onrender.com hostname.")
    env = dict(os.environ, NIGHTFRAME_PUBLIC_ORIGIN=f"https://{host}", NIGHTFRAME_MAIL_MODE="disabled",
               NIGHTFRAME_PROXY_TOKEN=secrets.token_urlsafe(32), PORT=os.environ.get("PORT", "10000"))
    shutdown = Event()

    def stop(_signal, _frame):
        shutdown.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with TemporaryDirectory(prefix="nightframe-demo-") as data:
        env.update(XDG_DATA_HOME=str(Path(data) / "caddy-data"), XDG_CONFIG_HOME=str(Path(data) / "caddy-config"))
        app = [sys.executable, "app.py", "--data", data, "--empty"]
        subprocess.run([*app, "install-portfolio-media", "--local-only"], cwd=ROOT, env=env, check=True)
        if shutdown.is_set():
            return 0
        children = []
        try:
            children.append(subprocess.Popen(
                [*app, "serve", "--production", "--bind", "127.0.0.1", "--port", "8090", "--temporary-demo"],
                cwd=ROOT, env=env))
            children.append(subprocess.Popen(
                ["caddy", "run", "--config", "deploy/render/Caddyfile", "--adapter", "caddyfile"],
                cwd=ROOT, env=env))
            while not shutdown.wait(0.5):
                if any(child.poll() is not None for child in children):
                    return 1
            return 0
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
            for child in children:
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
