"""Create private local Compose credentials. Rotation is explicit and service-specific."""

import argparse
import os
from pathlib import Path
from secrets import token_hex
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / ".opspilot-secrets"
NAMES = ("operator", "metrics", "webhook")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rotate", choices=NAMES, action="append", default=[])
    args = parser.parse_args()
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    if DIRECTORY.is_symlink():
        raise SystemExit("Use a private local secrets directory")
    DIRECTORY.chmod(0o700)
    for name in NAMES:
        path = DIRECTORY / name
        if path.exists() and name not in args.rotate:
            continue
        with NamedTemporaryFile(dir=DIRECTORY, mode="w", delete=False) as temporary:
            temporary.write(token_hex(32) + "\n")
        # Bind-mounted files must be readable by non-root containers. The parent is 0700.
        os.chmod(temporary.name, 0o644)
        os.replace(temporary.name, path)
        print(f"Created .opspilot-secrets/{name}")


if __name__ == "__main__":
    main()
