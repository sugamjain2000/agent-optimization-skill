"""Run the GECX-owned Kit tool from the consumer pin (Python 3.11+)."""
import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "sync"])
    parser.add_argument("--source", type=Path, help="use a local GECX checkout instead of fetching")
    parser.add_argument("--ref", help="new committed source revision for sync")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--verify-source", action="store_true", help="fetch the source commit for a full provenance check")
    args = parser.parse_args()
    if args.command == "check" and (args.ref or args.force):
        parser.error("--ref and --force apply to sync only")
    with (ROOT / "companion-kit.toml").open("rb") as stream:
        receipt = tomllib.load(stream)
    pin = receipt["companion-kit"]
    if args.command == "check" and not args.source and not args.verify_source:
        checker = ROOT / pin["destination"] / "tools/distribution.py"
        if hashlib.sha256(checker.read_bytes()).hexdigest() != receipt["files"]["tools/distribution.py"]:
            raise SystemExit("Kit distribution checker differs from the receipt")
        subprocess.run([sys.executable, str(checker), "check-receipt", "--consumer", str(ROOT)], check=True)
        return
    ref = args.ref or pin["commit"]
    with tempfile.TemporaryDirectory(prefix="companion-kit-source-") as temporary:
        checkout = Path(temporary)
        repository = args.source.resolve() if args.source else pin["upstream"]
        subprocess.run(["git", "init", "-q", str(checkout)], check=True)
        subprocess.run(["git", "-C", str(checkout), "fetch", "-q", "--depth", "1", str(repository), ref], check=True)
        subprocess.run(["git", "-C", str(checkout), "checkout", "-q", "FETCH_HEAD"], check=True)
        command = [sys.executable, str(checkout / "scripts/distribution/companion_kit.py"), args.command, "--consumer", str(ROOT)]
        if args.command == "sync":
            command += ["--ref", "HEAD"]
        if args.force:
            command += ["--force"]
        subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
