"""Stop real customer data from being committed to the public repository.

Used by the pre-commit hook (checks staged files) and by CI (--all).

Blocks:
* PDF / Excel / Word / CSV files anywhere except tests/fixtures/
* .env files (secrets)
* anything inside private_data/, data/ or eval/results/ (except their README)
* text that contains real-looking Lidl email addresses

    python scripts/check_private_data.py --all
    python scripts/check_private_data.py file1 file2 ...
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BINARY_DATA = {".pdf", ".xlsx", ".xls", ".xlsm", ".docx", ".doc", ".csv", ".png", ".jpg", ".jpeg"}
ALLOWED_DATA_DIRS = ("tests/fixtures/", "app/static/", "docs/images/")
PRIVATE_DIRS = ("private_data/", "data/", "eval/results/")
REAL_EMAIL = re.compile(r"[A-Za-z0-9._-]+@lidl\.fi\b", re.IGNORECASE)
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache"}
SELF = "scripts/check_private_data.py"


def problems_for(rel: str) -> list[str]:
    rel = rel.replace("\\", "/")
    out = []
    name = rel.rsplit("/", 1)[-1]
    if rel.startswith(PRIVATE_DIRS) and name not in ("README.md", ".gitkeep"):
        out.append("private folder (never commit real data)")
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        out.append("secrets file")
    suffix = Path(name).suffix.lower()
    if suffix in BINARY_DATA and not rel.startswith(ALLOWED_DATA_DIRS):
        out.append(f"{suffix} file outside tests/fixtures")
    path = ROOT / rel
    if rel != SELF and path.is_file() and suffix not in BINARY_DATA and path.stat().st_size < 2_000_000:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            text = ""
        if REAL_EMAIL.search(text):
            out.append("contains an @lidl.fi email address (real data?)")
    return out


def all_files() -> list[str]:
    try:
        res = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, text=True, check=True)
        return [line for line in res.stdout.splitlines() if line]
    except (OSError, subprocess.CalledProcessError):
        files = []
        for p in ROOT.rglob("*"):
            if p.is_file() and not any(part in SKIP_DIRS for part in p.parts):
                rel = p.relative_to(ROOT).as_posix()
                if not rel.startswith(PRIVATE_DIRS):
                    files.append(rel)
        return files


def main(argv: list[str]) -> int:
    files = all_files() if (not argv or argv == ["--all"]) else argv
    bad = {f: p for f in files if (p := problems_for(f))}
    if bad:
        print("Blocked: these files look like private data or secrets:\n")
        for f, p in bad.items():
            print(f"  {f}: {', '.join(p)}")
        print("\nKeep real orders and customer lists in private_data/ (git-ignored).")
        return 1
    print(f"OK: {len(files)} files checked, no private data found.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
