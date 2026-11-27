
#!/usr/bin/env python3

import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path


UUID = "isle@zickrian.github.io"

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "gnome-extension"

DATA = Path(
    os.environ.get("XDG_DATA_HOME")
    or Path.home() / ".local/share"
)

DEST = DATA / "gnome-shell/extensions" / UUID
BACKUPS = DATA / "isle/backups"


def run(*args):
    return subprocess.run(args, check=True)


def main():
    if not SOURCE.is_dir():
        raise SystemExit(f"Source not found: {SOURCE}")

    metadata = json.loads(
        (SOURCE / "metadata.json").read_text()
    )

    if metadata.get("uuid") != UUID:
        raise SystemExit("Extension UUID mismatch.")

    print("Running regression tests...")

    subprocess.run(
        ["bash", str(ROOT / "scripts/test-isle-regressions.sh")],
        cwd=ROOT,
        check=True,
    )

    print("All regression tests passed.")

    DEST.parent.mkdir(parents=True, exist_ok=True)
    BACKUPS.mkdir(parents=True, exist_ok=True)

    print(f"Source:      {SOURCE}")
    print(f"Destination: {DEST}")

    with tempfile.TemporaryDirectory(
        prefix="isle-install-",
        dir=DEST.parent,
    ) as temp:

        stage = Path(temp) / UUID

        print("Staging extension...")
        shutil.copytree(SOURCE, stage)

        print("Compiling GSettings schemas...")
        run(
            "glib-compile-schemas",
            "--strict",
            str(stage / "schemas"),
        )

        enabled = subprocess.check_output(
            ["gnome-extensions", "list", "--enabled"],
            text=True,
        ).splitlines()

        if UUID in enabled:
            print("Disabling Isle...")
            run("gnome-extensions", "disable", UUID)

        backup = None

        try:
            if DEST.exists():
                timestamp = datetime.now().strftime(
                    "%Y%m%d-%H%M%S-%f"
                )

                backup = BACKUPS / f"extension-{timestamp}"

                print(f"Creating backup: {backup}")
                DEST.rename(backup)

            print("Installing extension...")
            stage.rename(DEST)

        except Exception:
            if backup and backup.exists() and not DEST.exists():
                print("Restoring previous installation...")
                backup.rename(DEST)
            raise

    print("\nInstallation successful.")
    print("Log out and back in, then run:")
    print(f"gnome-extensions enable {UUID}")


if __name__ == "__main__":
    main()
