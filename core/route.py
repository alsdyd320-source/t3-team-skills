"""Recommend T3 delegate targets. No network, file changes or quota usage."""
import argparse
import json
import re
import sys
from pathlib import Path

MODELS = {
    "sol": ("codex", "gpt-6.2-sol"),
    "astra": ("codex", "gpt-6.3-astra"),
    "sonnet": ("claudeAgent", "claude-sonnet-5-6"),
    "opus": ("claudeAgent", "claude-opus-5-6"),
    "fable": ("claudeAgent", "claude-fable-5-2"),
    "neon": ("antigravity", "gemini-4-neon"),
}
LEVELS = {"tiny": None, "repeat": "low", "feature": "medium",
          "build": "high", "complex": "medium", "risk": "high", "docs": None}
BUILDER_LIMIT = 4
DEFAULT_CONFIG = {
    "max_parallel_builders": BUILDER_LIMIT,
    "max_review_rounds": 3,
    "providers": list(dict.fromkeys(provider for provider, _ in MODELS.values())),
    "models": {},
    "auto_update_models": True,
    "neon_min_remaining": {"5h": 20, "weekly": 5},
}


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("config must be a JSON object.")
    for key in config.keys() - DEFAULT_CONFIG.keys():
        raise ValueError(f"Unknown config key: {key!r}.")
    config = DEFAULT_CONFIG | config
    if type(config["auto_update_models"]) is not bool:
        raise ValueError("auto_update_models must be true or false.")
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
    defaults, minimum = DEFAULT_CONFIG["neon_min_remaining"], config["neon_min_remaining"]
    if not isinstance(minimum, dict) or minimum.keys() - defaults.keys() or any(
            type(value) is not int or not 0 <= value <= 100 for value in minimum.values()):
        raise ValueError(f"neon_min_remaining must map {', '.join(defaults)} to a percentage from 0 to 100.")
    config["neon_min_remaining"] = defaults | minimum
    return config


def resolve_models(config, catalog=None):
    """Return the effective IDs, catalog-driven changes, and source for each role."""
    pins = config["models"]
    models = {role: pins.get(role, slug) for role, (_, slug) in MODELS.items()}
    sources = {role: "pinned" if role in pins else "bundled" for role in MODELS}
    updates = {}
    if catalog is None or not config["auto_update_models"]:
        return models, updates, sources

    entries = []
    for entry in catalog:
        if not isinstance(entry, str) or not re.fullmatch(r"[^:\s]+:\S+", entry):
            raise ValueError(f"Catalog entry must be provider:modelId without whitespace: {entry!r}.")
        entries.append(entry.split(":", 1))  # model IDs may contain colons

    version = r"[0-9]{1,3}(?:[.-][0-9]{1,3})*"
    for role, (provider, bundled) in MODELS.items():
        if role in pins:
            continue
        start, end = re.search(version, bundled).span()
        family = re.compile(re.escape(bundled[:start]) + f"({version})" + re.escape(bundled[end:]))
        candidates = []
        for entry_provider, slug in entries:
            if entry_provider == provider and (match := family.fullmatch(slug)):
                number = tuple(int(part) for part in re.split(r"[.-]", match[1]))
                candidates.append((number, slug))
        if candidates:
            # equal versions: keep the bundled spelling, otherwise the first listed
            _, slug = max(candidates, key=lambda candidate: (candidate[0], candidate[1] == bundled))
            models[role] = slug
            sources[role] = "catalog"
            if slug != bundled:
                updates[role] = {"from": bundled, "to": slug}
    return models, updates, sources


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


def enabled_roles(config, available_models=None):
    """Roles whose provider is enabled, narrowed to available_models when given."""
    if available_models is not None:
        if not isinstance(available_models, list) or not available_models:
            raise ValueError("available models must be a nonempty list of model roles.")
        for role in available_models:
            if not isinstance(role, str) or role not in MODELS:
                raise ValueError(f"available models contains an unknown role: {role!r}.")
    return [role for role, (provider, _) in MODELS.items() if provider in config["providers"]
            and (available_models is None or role in available_models)]


def require_enabled(label, role, config, enabled):
    if MODELS[role][0] not in config["providers"]:
        raise ValueError(f"{label} {role!r} uses disabled provider {MODELS[role][0]!r}.")
    if role not in enabled:
        raise ValueError(f"{label} {role!r} is not in the available models {enabled}.")


def dispute_plan(issue, response, evidence, *, severity="normal", repeated=False, mediated=False):
    """Choose the next step for a disputed finding. evidence is what the lead has verified."""
    for name, value, allowed in (
            ("issue", issue, ("style", "implementation", "requirements", "architecture", "security", "data")),
            ("response", response, ("pending", "accept", "contest", "unavailable")),
            ("evidence", evidence, ("untested", "confirmed", "refuted", "inconclusive")),
            ("severity", severity, ("normal", "major"))):
        if value not in allowed:
            raise ValueError(f"{name} must be one of {', '.join(allowed)}: {value!r}.")
    if type(repeated) is not bool or type(mediated) is not bool:
        raise ValueError("repeated and mediated must be true or false.")
    important = severity == "major" or issue in ("security", "data")
    if response == "pending":
        action, reason = "reply", "awaiting_response"
    elif evidence == "refuted":  # verified evidence outranks the author's answer
        action, reason = "dismiss", "evidence_refuted"
    elif evidence == "confirmed":
        action, reason = "fix", "evidence_confirmed"
    elif response == "accept":
        action, reason = "fix", "author_accepted"
    elif evidence == "untested":
        action, reason = "test", "evidence_untested"
    elif mediated:
        action, reason = "lead", "already_mediated"
    elif issue == "style" and not important:
        action, reason = "lead", "style_preference"
    elif repeated:
        action, reason = "mediate", "repeated_conflict"
    elif important or issue in ("requirements", "architecture"):
        action, reason = "mediate", "serious_inconclusive"
    else:
        action, reason = "lead", "minor_inconclusive"
    return {"action": action, "reason": reason, "blocked": important and action != "dismiss"}


def target(model, level, models):
    provider, slug = MODELS[model]
    key = "reasoningEffort" if provider == "codex" else "effort"
    return {"providerInstanceId": provider, "model": models.get(model, slug),
            "options": {key: level} if level else {}}


def route(kind, *, worker=None, author=None, lead=None, review=False, git=False, level=None,
          review_level=None, mode="auto", pieces=None, config=None, review_only=False,
          available_models=None, reviewer=None, catalog=None, save=None):
    """pieces counts independently writable units, not the number of changed files."""
    config = validate_config({} if config is None else config)
    providers = config["providers"]
    models, updates, _ = resolve_models(config, catalog)
    metadata = {"model_updates": updates} if updates else {}
    if save not in (None, "gpt", "claude"):
        raise ValueError(f"save must be gpt or claude: {save!r}.")
    saved = {"gpt": "codex", "claude": "claudeAgent"}.get(save)
    if saved:
        metadata["saving"] = {"provider": saved,
                              "lead_uses_saved_provider": MODELS.get(lead or "astra", (None,))[0] == saved}
    enabled = enabled_roles(config, available_models)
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
        return {"action": "review",
                "review": review_for(kind, author, review_level, config, enabled, reviewer, models=models, saved=saved),
                **metadata}
    review = review or review_level is not None or reviewer is not None
    if mode == "team" and review:
        raise ValueError("Use --mode check to request an independent review.")
    if kind == "tiny" and not worker and mode == "auto":
        if not review:
            return {"action": "direct", **metadata}
        if not (author or lead):
            raise ValueError("리뷰 대상의 구현 모델을 --author 또는 --worker로 지정하세요.")
    serious = kind in ("risk", "complex")
    if not worker:
        # Prefer the lead's family for decisions and the other family for implementation.
        codex_lead = lead in (None, "astra", "sol")
        if serious:
            candidates = (("astra", "fable", "opus") if codex_lead else
                          ("opus", "fable", "astra") if lead == "opus" else ("fable", "astra", "opus"))
        elif kind == "build":
            candidates = ("opus", "astra", "fable") if codex_lead else ("astra", "opus", "fable")
        else:
            # The larger models only matter when available_models leaves out both Sonnet and Sol.
            candidates = (("sonnet", "sol", "opus", "astra", "fable") if codex_lead
                          else ("sol", "sonnet", "astra", "opus", "fable"))
            if kind == "docs":
                candidates = ("neon", *candidates)
        if not serious:  # stable sort: the saved family moves last, the rest keeps its order
            candidates = sorted(candidates, key=lambda role: MODELS[role][0] == saved)
        if kind == "tiny" and mode == "auto" and lead and lead != "neon" and not author:
            candidates = (lead, *candidates)
        if reviewer and not serious and not author:
            # Honour the named reviewer before choosing an automatic implementation target.
            require_enabled("Reviewer", reviewer, config, enabled)
            candidates = [role for role in candidates if MODELS[role][0] != MODELS[reviewer][0]]
        worker = next((role for role in candidates if role in enabled), None)
        if worker is None:
            raise ValueError(f"No worker is available for {kind} with providers {providers} "
                             f"and enabled models {enabled}.")
    else:
        require_enabled("Worker", worker, config, enabled)
    if worker == "neon" and (kind != "docs" or level):
        raise ValueError("Neon은 문서 작성에만 작업자로 배정합니다. 추론 설정은 제공사에 맡깁니다.")
    if serious and worker in ("sol", "sonnet"):
        raise ValueError("설계와 고위험 판단은 리드가 맡고 확정된 부분만 별도로 배정하세요.")
    effort = None if worker == "neon" else level or LEVELS[kind] or "low"
    result = {"action": "lead" if serious else "implement",
              "target": target(worker, effort, models),
              "isolation": "worktree" if git and not serious else "shared",
              "builder_isolation": "worktree" if git else "shared"}
    result["max_parallel_builders"] = min(pieces, config["max_parallel_builders"], BUILDER_LIMIT) if git else 1
    if mode == "check" or (mode == "auto" and (review or serious or kind == "build")):
        result["review"] = review_for(kind, author or worker, review_level, config, enabled, reviewer, models=models, saved=saved)
    return result | metadata


def review_for(kind, author, review_level, config, enabled, reviewer=None, *, models=None, saved=None):
    providers = config["providers"]
    if models is None:
        models = config["models"]
    serious = kind in ("risk", "complex", "build")
    family = MODELS[author][0]
    same_family = False
    if reviewer is not None:
        if reviewer == "neon":
            raise ValueError("Neon은 독립 코드 리뷰를 대체할 수 없습니다. 추가 검증은 verify를 쓰세요.")
        require_enabled("Reviewer", reviewer, config, enabled)
        if MODELS[reviewer][0] == family:
            raise ValueError(f"Reviewer {reviewer!r} is in the same family as author {author!r}; "
                             "choose a reviewer or --worker/--author from another family.")
    else:
        orders = {"codex": ("astra", "sol") if serious else ("sol", "astra"),
                  "claudeAgent": ("opus", "fable", "sonnet") if kind == "build" else
                                 ("fable", "opus", "sonnet") if serious else ("sonnet", "opus", "fable")}
        # Automatic high-risk cross-review stays with senior candidates.
        fallback = orders.pop(family, ())  # Neon has none: both remaining families are cross-family
        # Only Neon's work leaves two families here; then the saved one goes last.
        reviewer = next((role for provider in sorted(orders, key=lambda provider: provider == saved)
                         for role in orders[provider]
                         if role in enabled and (kind != "risk" or role not in ("sol", "sonnet"))), None)
        same_family = reviewer is None
    if same_family:
        author_slug = models.get(author, MODELS[author][1])
        available = [role for role in fallback if role in enabled]
        reviewer = next((role for role in available
                         if models.get(role, MODELS[role][1]) != author_slug),
                        available[0] if available else None)
        if reviewer is None and kind == "risk":
            return {"role": "review", "author": author, "blocked": True, "reason": "no_reviewer"}
        if reviewer is None:
            raise ValueError(f"No reviewer is available for author {author!r} with providers {providers} "
                             f"and enabled models {enabled}.")
    review_effort = review_level or ("high" if serious else "medium")
    review = {"role": "review", "isolation": "shared", "author": author,
              "target": target(reviewer, review_effort, models),
              "max_rounds": config["max_review_rounds"]}
    if same_family:
        review["same_family"] = True
        if kind == "risk":  # cross-family review is mandatory here: hold completion
            review["blocked"] = True
    return review


def selection_details(result, args, config):
    """Explain the recommendation inputs, without claiming an actual dispatch."""
    details = {"kind": args["kind"], "lead": args["lead"] or "astra",
               "eligible": enabled_roles(config, args["available_models"]),
               "availability": "provided" if args["available_models"] is not None else "config_only"}
    for role, part, level in (("worker", result, "level"),
                              ("reviewer", result.get("review", {}), "review_level")):
        if part.get("blocked"):
            details[role] = {"blocked": part.get("reason", "no_cross_family_reviewer")}
        elif "target" in part:
            policy = "task_and_lead" if role == "worker" else (
                "same_family_fallback" if part.get("same_family") else "cross_family")
            details[role] = {
                "model_source": "explicit" if args[role] else policy,
                "effort_source": ("provider" if not part["target"]["options"] else
                                  "explicit" if args[level] else "task_default"),
            }
    return details


def advisory_cli(command, argv):
    """One recommendation per finding. The lead keeps the evidence and decision."""
    parser = argparse.ArgumentParser(prog=f"route.py {command}", allow_abbrev=False)
    parser.add_argument("--author", required=True, choices=MODELS)
    parser.add_argument("--reviewer", required=command == "dispute", choices=MODELS)
    parser.add_argument("--available-models", help="confirmed model roles, comma-separated")
    parser.add_argument("--catalog", help="comma-separated provider:modelId entries")
    parser.add_argument("--neon-involved", action="store_true",
                        help="exclude Neon if involved in earlier work on this issue")
    if command == "dispute":
        parser.add_argument("--issue", required=True, help="style, implementation, requirements, architecture, security, data")
        parser.add_argument("--response", default="pending", help="pending, accept, contest, unavailable")
        parser.add_argument("--evidence", default="untested", help="untested, confirmed, refuted, inconclusive")
        parser.add_argument("--severity", default="normal", help="normal, major")
        parser.add_argument("--repeated", action="store_true")
        parser.add_argument("--mediated", action="store_true")
    else:
        parser.add_argument("--scope", choices=("requirements", "design", "docs"), required=True)
    a = parser.parse_args(argv)
    try:
        config, _ = load_config(Path.home() / ".config/t3-team/config.json")
        models, updates, _ = resolve_models(config, a.catalog.split(",") if a.catalog is not None else None)
        enabled = enabled_roles(config, a.available_models.split(",") if a.available_models is not None else None)
        if command == "dispute":
            plan = dispute_plan(a.issue, a.response, a.evidence, severity=a.severity,
                                repeated=a.repeated, mediated=a.mediated)
        else:
            plan = {"action": "verify", "reason": a.scope, "blocked": False}
    except ValueError as error:
        parser.error(str(error))
    plan.update(author=a.author, reviewer=a.reviewer, final_decision="lead")
    if plan["action"] in ("verify", "mediate"):
        if a.neon_involved or "neon" in (a.author, a.reviewer):
            unavailable = "neon_already_involved"
        elif a.available_models is None or "neon" not in enabled:
            unavailable = "neon_not_confirmed"
        elif config["models"].get("neon", MODELS["neon"][1]) != MODELS["neon"][1]:
            unavailable = "neon_identity_unconfirmed"
        else:
            unavailable = None
        if unavailable:
            plan.update(action="lead", advisory_unavailable=unavailable)
        else:
            plan.update(target=target("neon", None, models), role="research",
                        isolation="shared", read_only=True, advisory_only=True)
    if updates:
        plan["model_updates"] = updates
    return plan


if __name__ == "__main__":
    if sys.argv[1:2] in (["dispute"], ["verify"]):
        print(json.dumps(advisory_cli(sys.argv[1], sys.argv[2:]), indent=2))
        sys.exit(0)
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Additional commands: dispute --help, verify --help")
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
    parser.add_argument("--reviewer", choices=MODELS,
                        help="request review by this model; must be from another family than the author")
    parser.add_argument("--review-only", action="store_true", help="review existing changes by --author; no implementation")
    parser.add_argument("--save", choices=("gpt", "claude"), help="prefer builders outside this family; reviews stay cross-family")
    parser.add_argument("--git", action="store_true", help="builder has an isolated Git checkout")
    parser.add_argument("--providers", help="comma-separated provider IDs for this invocation")
    parser.add_argument("--available-models",
                        help="comma-separated model roles usable in this invocation, e.g. astra,opus,sol")
    parser.add_argument("--catalog", help="comma-separated provider:modelId entries")
    parser.add_argument("--explain", action="store_true", help="include model and effort selection details")
    parser.add_argument("--show-config", action="store_true", help="print the effective configuration")
    args = vars(parser.parse_args())
    explain = args.pop("explain")
    show_config = args.pop("show_config")
    providers = args.pop("providers")
    if args["available_models"] is not None:
        args["available_models"] = args["available_models"].split(",")
    if args["catalog"] is not None:
        args["catalog"] = args["catalog"].split(",")
    if not show_config and args["kind"] is None:
        parser.error("the following arguments are required: kind")
    try:
        path = Path.home() / ".config/t3-team/config.json"
        config, exists = load_config(path)
        if providers is not None:
            config = validate_config(config | {"providers": providers.split(",")})
        if show_config:
            enabled = enabled_roles(config, args["available_models"])
            models, _, sources = resolve_models(config, args["catalog"])
            result = {"path": str(path), "exists": exists, **config}
            result["effective_max_parallel_builders"] = min(config["max_parallel_builders"], BUILDER_LIMIT)
            result["models"] = {
                role: {"providerInstanceId": provider,
                       "model": models[role],
                       "source": sources[role],
                       "enabled": role in enabled}
                for role, (provider, _) in MODELS.items()
            }
        else:
            result = route(**args, config=config)
            if explain:
                result["selection"] = selection_details(result, args, config)
        print(json.dumps(result, indent=2))
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
