"""Recommend T3 delegate targets. No network, file changes or quota usage."""
import argparse
import json
from pathlib import Path

MODELS = {
    "sol": ("codex", "gpt-6.2-sol"),
    "astra": ("codex", "gpt-6.3-astra"),
    "sonnet": ("claudeAgent", "claude-sonnet-5-5"),
    "opus": ("claudeAgent", "claude-opus-5-5"),
    "fable": ("claudeAgent", "claude-fable-5-2"),
    "neon": ("antigravity", "gemini-4-neon"),
}
LEVELS = {"tiny": None, "repeat": "low", "feature": "medium",
          "complex": "medium", "risk": "high", "docs": None}
BUILDER_LIMIT = 4
DEFAULT_CONFIG = {
    "max_parallel_builders": BUILDER_LIMIT,
    "max_review_rounds": 3,
    "providers": list(dict.fromkeys(provider for provider, _ in MODELS.values())),
    "models": {},
}


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("config must be a JSON object.")
    for key in config.keys() - DEFAULT_CONFIG.keys():
        raise ValueError(f"Unknown config key: {key!r}.")
    config = DEFAULT_CONFIG | config
    for key, maximum in (("max_parallel_builders", 8), ("max_review_rounds", 5)):
        if type(config[key]) is not int or not 1 <= config[key] <= maximum:
            raise ValueError(f"{key} must be an integer from 1 to {maximum}.")
    providers = config["providers"]
    if not isinstance(providers, list) or not providers:
        raise ValueError("providers must be a nonempty list of provider IDs.")
    for provider in providers:
        if provider not in DEFAULT_CONFIG["providers"]:
            raise ValueError(f"providers contains an unknown provider ID: {provider!r}.")
        if providers.count(provider) > 1:
            raise ValueError(f"providers lists {provider!r} more than once.")
    models = config["models"]
    if not isinstance(models, dict):
        raise ValueError("models must be an object keyed by model role.")
    for role, slug in models.items():
        if role not in MODELS:
            raise ValueError(f"models contains an unknown role: {role!r}.")
        if not isinstance(slug, str) or slug.split() != [slug]:
            raise ValueError(f"models.{role} must be a model ID string without spaces.")
    return config


def load_config(path):
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return validate_config({}), False
    except (OSError, UnicodeError) as error:
        raise ValueError(f"Cannot read config {path}: {error}") from error
    try:
        return validate_config(json.loads(raw)), True
    except ValueError as error:
        raise ValueError(f"Invalid config {path}: {error}") from error


def target(model, level, models):
    provider, slug = MODELS[model]
    key = "reasoningEffort" if provider == "codex" else "effort"
    return {"providerInstanceId": provider, "model": models.get(model, slug),
            "options": {key: level} if level else {}}


def route(kind, *, worker=None, author=None, lead=None, review=False, git=False, level=None,
          review_level=None, mode="auto", pieces=None, config=None, review_only=False):
    """pieces counts independently writable units, not the number of changed files."""
    config = validate_config({} if config is None else config)
    providers, models = config["providers"], config["models"]
    if review_only and (git or pieces is not None):
        raise ValueError("--review-only cannot be combined with --git or --pieces.")
    if pieces is None:
        pieces = 1
    if mode not in ("auto", "team", "check") or type(pieces) is not int or pieces < 1:
        raise ValueError("Choose auto, team or check and at least one independent unit.")
    if review_only:
        if not author:
            raise ValueError("--review-only requires --author.")
        if worker or level or mode != "auto":
            raise ValueError("--review-only cannot be combined with --worker, --level or --mode team/check.")
        return {"action": "review", "review": review_for(kind, author, review_level, config)}
    review = review or review_level is not None
    if mode == "team" and review:
        raise ValueError("Use --mode check to request an independent review.")
    if kind == "tiny" and not worker and mode == "auto":
        if not review:
            return {"action": "direct"}
        author = author or lead
        if not author:
            raise ValueError("리뷰 대상의 구현 모델을 --author 또는 --worker로 지정하세요.")
    serious = kind in ("risk", "complex")
    if not worker:
        # Prefer the lead's family for decisions and the other family for implementation.
        codex_lead = lead in (None, "astra", "sol")
        if serious:
            candidates = ("astra", "fable", "opus") if codex_lead else ("fable", "astra", "opus")
        else:
            candidates = ("sonnet", "sol") if codex_lead else ("sol", "sonnet")
            if kind == "docs":
                candidates = ("neon", *candidates)
        worker = next((role for role in candidates if MODELS[role][0] in providers), None)
        if worker is None:
            raise ValueError(f"No worker is available for {kind} with providers {providers}.")
    elif MODELS[worker][0] not in providers:
        raise ValueError(f"Worker {worker!r} uses disabled provider {MODELS[worker][0]!r}.")
    if worker == "neon" and (kind != "docs" or level):
        raise ValueError("Neon은 문서 전용이며 추론 설정은 제공사에 맡깁니다.")
    if serious and worker in ("sol", "sonnet"):
        raise ValueError("설계와 고위험 판단은 리드가 맡고 확정된 부분만 별도로 배정하세요.")
    effort = None if worker == "neon" else level or LEVELS[kind] or "low"
    result = {"action": "lead" if serious else "implement",
              "target": target(worker, effort, models),
              "isolation": "worktree" if git and not serious else "shared",
              "builder_isolation": "worktree" if git else "shared"}
    result["max_parallel_builders"] = min(pieces, config["max_parallel_builders"], BUILDER_LIMIT) if git else 1
    if mode == "check" or (mode == "auto" and (review or serious)):
        result["review"] = review_for(kind, author or worker, review_level, config)
    return result


def review_for(kind, author, review_level, config):
    providers, models = config["providers"], config["models"]
    serious = kind in ("risk", "complex")
    family = MODELS[author][0]
    if family == "codex":
        cross_family = ("fable", "opus") if serious else ("sonnet",)
        fallback = ("astra", "sol") if serious else ("sol", "astra")
    else:
        cross_family = ("astra",) if serious else ("sol",)
        fallback = ()
        if family == "claudeAgent":
            fallback = ("fable", "opus") if serious else ("sonnet", "opus")
        else:  # Neon: Claude is another family too
            cross_family += ("fable", "opus") if serious else ("sonnet",)
    reviewer = next((role for role in cross_family if MODELS[role][0] in providers), None)
    same_family = reviewer is None
    if same_family:
        author_slug = models.get(author, MODELS[author][1])
        available = [role for role in fallback if MODELS[role][0] in providers]
        reviewer = next((role for role in available
                         if models.get(role, MODELS[role][1]) != author_slug),
                        available[0] if available else None)
        if reviewer is None and kind == "risk":
            return {"role": "review", "author": author, "blocked": True, "reason": "no_reviewer"}
        if reviewer is None:
            raise ValueError(f"No reviewer is available for author {author!r} with providers {providers}.")
    review_effort = review_level or ("high" if serious else "medium")
    review = {"role": "review", "isolation": "shared", "author": author,
              "target": target(reviewer, review_effort, models),
              "max_rounds": config["max_review_rounds"]}
    if same_family:
        review["same_family"] = True
        if kind == "risk":  # cross-family review is mandatory here: hold completion
            review["blocked"] = True
    return review


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", nargs="?", choices=LEVELS)
    parser.add_argument("--mode", choices=("auto", "team", "check"), default="auto")
    parser.add_argument("--pieces", type=int, help="independent implementation tasks")
    parser.add_argument("--worker", choices=MODELS)
    parser.add_argument("--author", choices=MODELS, help="actual author of the changes under review")
    parser.add_argument("--lead", choices=MODELS, help="lead model for recommendations (default: astra)")
    levels = ("low", "medium", "high", "xhigh")
    parser.add_argument("--level", choices=levels)
    parser.add_argument("--review-level", choices=levels, help="request review with independent effort")
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--review-only", action="store_true", help="review existing changes by --author; no implementation")
    parser.add_argument("--git", action="store_true", help="builder has an isolated Git checkout")
    parser.add_argument("--providers", help="comma-separated provider IDs for this invocation")
    parser.add_argument("--show-config", action="store_true", help="print the effective configuration")
    args = vars(parser.parse_args())
    show_config = args.pop("show_config")
    providers = args.pop("providers")
    if not show_config and args["kind"] is None:
        parser.error("the following arguments are required: kind")
    try:
        path = Path.home() / ".config/t3-team/config.json"
        config, exists = load_config(path)
        if providers is not None:
            config = validate_config(config | {"providers": providers.split(",")})
        if show_config:
            result = {"path": str(path), "exists": exists, **config}
            result["effective_max_parallel_builders"] = min(config["max_parallel_builders"], BUILDER_LIMIT)
            result["models"] = {
                role: {"providerInstanceId": provider,
                       "model": config["models"].get(role, slug),
                       "enabled": provider in config["providers"]}
                for role, (provider, slug) in MODELS.items()
            }
        else:
            result = route(**args, config=config)
        print(json.dumps(result, indent=2))
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
