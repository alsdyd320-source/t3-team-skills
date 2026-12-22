"""Per-T3-thread switch for the visual critique. Independent of the t3-team modes."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def session(action):
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if not thread:
        raise ValueError("T3CODE_THREAD_ID is missing. Open a T3 Code conversation.")
    root = Path.home() / ".local/state/t3-team-visual"
    state = root / sha256(thread.encode()).hexdigest()
    if action == "on":
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile("w", dir=root, delete=False) as temp:
            temp.write("on")
        path = Path(temp.name)
        try:
            path.replace(state)
        except OSError:
            path.unlink(missing_ok=True)
            raise
    elif action == "off":
        state.unlink(missing_ok=True)
    return {"visual": "on" if state.exists() else "off"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("on", "off", "status"))
    try:
        print(json.dumps(session(parser.parse_args().action)))
    except (OSError, ValueError) as error:
        parser.error(str(error))
