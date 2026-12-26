"""Load an evidence bundle (a folder of files) into one Python dictionary."""
import json
from pathlib import Path


def load_bundle(folder: str) -> dict:
    path = Path(folder)
    if not path.is_dir():
        raise FileNotFoundError(f"Evidence folder not found: {folder}")
    diff_file = path / "change.diff"
    pods_file = path / "pods.json"
    previous_file = path / "previous_logs.txt"
    return {
        "case": path.name,
        "alert": json.loads((path / "alert.json").read_text(encoding="utf-8")),
        "metrics": json.loads((path / "metrics.json").read_text(encoding="utf-8")),
        "events": json.loads((path / "events.json").read_text(encoding="utf-8")),
        "logs": [
            line
            for line in (path / "logs.txt").read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ],
        # The Git diff is optional: case B has none on purpose.
        "change_diff": diff_file.read_text(encoding="utf-8") if diff_file.exists() else None,
        # Optional: pod status and logs from before a restart (crash loops, OOM kills).
        "pods": json.loads(pods_file.read_text(encoding="utf-8")) if pods_file.exists() else [],
        "previous_logs": previous_file.read_text(encoding="utf-8").splitlines() if previous_file.exists() else [],
    }