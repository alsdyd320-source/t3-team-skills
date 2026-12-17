"""Per-T3-thread preferences. Never store prompts, credentials or project paths."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

MODES = ("team", "check")


def session(action, mode=None):
    if action not in ("on", "once", "off", "status"):
        raise ValueError("Unknown action")
    if action in ("on", "once") and mode not in MODES:
        raise ValueError("Choose team or check")
    if action in ("off", "status") and mode is not None:
        raise ValueError(f"{action} does not take a mode")
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if not thread:
        raise ValueError("T3CODE_THREAD_ID is missing. Open a T3 Code conversation.")
    root = Path.home() / ".local/state/t3-team"
    state = root / sha256(thread.encode()).hexdigest()
    if action == "off":
        state.unlink(missing_ok=True)
        saved = None
    elif action == "on":
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = NamedTemporaryFile("w", dir=root, delete=False)
        path = Path(temp.name)
        try:
            with temp:
                temp.write(mode)
            path.replace(state)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        saved = mode
    else:
        try:
            saved = state.read_text()
        except FileNotFoundError:
            saved = None
        if saved is not None and saved not in MODES:
            raise ValueError("Invalid session state. Use off to reset.")
    active = mode if action == "once" else saved
    return {"saved": saved or "off", "effective": active or "off",
            "independent_review": active == "check"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("on", "once", "off", "status"))
    parser.add_argument("mode", choices=MODES, nargs="?")
    try:
        print(json.dumps(session(**vars(parser.parse_args()))))
    except (OSError, ValueError) as error:
        parser.error(str(error))
