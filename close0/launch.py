import importlib.util
import os
import subprocess
import sys
from pathlib import Path


def main():
    if not Path("out/current").exists():
        from .__main__ import close

        close("data/lenskart")
    if importlib.util.find_spec("streamlit"):
        return subprocess.call(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                "streamlit_app.py",
                "--server.address=127.0.0.1",
                "--server.port=8766",
                "--server.headless=" + os.getenv("CLOSE_HEADLESS", "true"),
                "--browser.gatherUsageStats=false",
            ]
        )
    from .ui import serve

    serve()


if __name__ == "__main__":
    raise SystemExit(main())
