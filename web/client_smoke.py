"""Optional offline client integration test. Run python web/client_smoke.py with Node 22+.

Exercise the JavaScript application against a temporary local server with a minimal
document adapter. This checks rendering logic and the API, not browser layout.
"""
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import uvicorn

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from lab.api import create_app


def main():
    node = shutil.which("node")
    if not node:
        raise SystemExit("This optional client integration check needs Node 22 or later.")
    with tempfile.TemporaryDirectory() as scratch, socket.socket() as sock:
        root = Path(scratch)
        for name in ("app.js", "chart.js", "ui.js", "client_smoke.mjs"):
            shutil.copyfile(HERE / name, root / name)
        # Access lexical state from the test copy without exposing it in production.
        with (root / "app.js").open("a", encoding="utf-8") as stream:
            stream.write("\nexport { s, commands, route };\n")
        (root / "package.json").write_text('{"type":"module"}', encoding="utf-8")
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = create_app(root / "data", port=port)
        service = uvicorn.Server(uvicorn.Config(app, log_level="error", proxy_headers=False))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if service.started:
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("Test server unavailable")
            subprocess.run(
                [node, "client_smoke.mjs", str(port)], cwd=root, check=True, timeout=120
            )
        finally:
            service.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    main()
