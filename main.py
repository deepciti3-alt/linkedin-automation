"""LinkedIn Ghostwriter - entry point.  Run:  python main.py help"""
import os
import subprocess
import sys
from pathlib import Path


def _ensure_packages() -> None:
    """Install the required packages automatically the first time (fixes 'No module named yaml')."""
    try:
        import requests  # noqa: F401
        import yaml  # noqa: F401
        if os.name == "nt":
            import tzdata  # noqa: F401  (time zones on Windows)
        return
    except ImportError:
        pass
    req = Path(__file__).resolve().with_name("requirements.txt")
    if sys.stdout is not None:
        print("First run: installing the packages this tool needs (one time, about a minute)...\n")
    flags = 0x08000000 if (os.name == "nt" and sys.stdout is None) else 0  # no window when run in the background
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(req)],
                       creationflags=flags)
    if r.returncode != 0:
        if sys.stdout is not None:
            print("\nCould not install the packages. Check your internet connection, then double-click setup.bat again.")
        sys.exit(1)


_ensure_packages()

from bot.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
