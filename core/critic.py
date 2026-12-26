"""Pick who looks at a visual result: Neon while it is usable, otherwise a model of another family.

Asks the Antigravity CLI which models and how much quota the account has. Starts no agent and
changes nothing. Neon is chosen only when both answers confirm it; any doubt picks the substitute."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I leaves the script's folder out
from route import MODELS, enabled_roles, load_config, resolve_models, target, validate_config

# By the family that made the result: whoever looks at it must come from another one.
SUBSTITUTES = {"claudeAgent": ("astra",), "codex": ("opus", "fable"), "antigravity": ("astra", "opus")}


def ask(*command):
    """What one agy command prints, or None when there is no answer."""
    program = shutil.which("agy")
    if program is None:
        return None
    try:
        done = subprocess.run([program, *command], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=30, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def neon_state(model, minimum):
    """(reason, details). The reason is None only when Neon is listed and has quota left."""
    listed = ask("models")
    if listed is None:
        return "unconfirmed", {}
    # agy lists one entry for each effort, such as gemini-4-neon-high.
    name = re.compile(re.escape(model) + r"(?:-(?:low|medium|high|xhigh|max))?")
    if not any(name.fullmatch(line.split()[0]) for line in listed.splitlines() if line.strip()):
        return "not_offered", {}
    remaining, refills = {}, {}
    try:
        for group in json.loads(ask("usage", "--json"))["command"]["data"]["groups"]:
            if not re.search(r"\bneon\b", group["description"], re.IGNORECASE):
                continue
            for bucket in group["buckets"]:
                window, left = bucket["window"], bucket["remaining_fraction"]
                if type(left) not in (int, float) or not 0 <= left <= 1:
                    return "unconfirmed", {}
                if window not in remaining or left * 100 < remaining[window]:
                    remaining[window] = round(left * 100, 1)
                    refills[window] = bucket.get("reset_time")
    except (KeyError, TypeError, ValueError, AttributeError):
        return "unconfirmed", {}
    if not remaining:
        return "unconfirmed", {}
    details = {"remaining_percent": remaining}
    # A window this version does not know gets the stricter limit.
    low = [window for window, left in remaining.items()
           if left < minimum.get(window, max(minimum.values()))]
    if low:
        details["refills_at"] = {window: refills[window] for window in low}
        return "quota_low", details
    return None, details


def choose(author, *, neon_failed=False, available_models=None, catalog=None, config=None):
    config = validate_config({} if config is None else config)
    models, updates, _ = resolve_models(config, catalog)
    enabled = enabled_roles(config, available_models)
    details = {}
    if author == "neon":
        reason = "author_is_neon"
    elif "neon" not in enabled:
        reason = "not_enabled"
    elif neon_failed:
        reason = "neon_failed"
    else:
        reason, details = neon_state(models["neon"], config["neon_min_remaining"])
    if reason is None:
        role, use, level = "neon", "neon", None
    else:
        role = next((role for role in SUBSTITUTES[MODELS[author][0]] if role in enabled), None)
        use, level = "substitute" if role else "none", "medium"
    result = {"use": use, "reason": reason or "confirmed", "author": author, **details}
    if role:
        result["target"] = target(role, level, models)
    if updates:
        result["model_updates"] = updates
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--author", required=True, choices=MODELS, help="actual author of the visual result")
    parser.add_argument("--neon-failed", action="store_true",
                        help="Neon was asked for this look and stopped before it answered")
    parser.add_argument("--available-models",
                        help="model roles confirmed in T3, comma-separated; name neon here when T3 lists it")
    parser.add_argument("--catalog", help="comma-separated provider:modelId entries")
    a = parser.parse_args()
    try:
        config, _ = load_config(Path.home() / ".config/t3-team/config.json")
        print(json.dumps(choose(
            a.author, neon_failed=a.neon_failed, config=config,
            available_models=None if a.available_models is None else a.available_models.split(","),
            catalog=None if a.catalog is None else a.catalog.split(",")), indent=2))
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
