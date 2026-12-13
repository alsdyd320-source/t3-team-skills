"""Recommend T3 delegate targets. No network, file changes or quota usage."""
import argparse
import json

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


def target(model, level):
    provider, slug = MODELS[model]
    key = "reasoningEffort" if provider == "codex" else "effort"
    return {"providerInstanceId": provider, "model": slug,
            "options": {key: level} if level else {}}


def route(kind, *, worker=None, author=None, review=False, git=False, level=None,
          review_level=None, mode="auto", pieces=1):
    """pieces counts independently writable units, not the number of changed files."""
    if mode not in ("auto", "team", "check") or pieces < 1:
        raise ValueError("Choose auto, team or check and at least one independent unit.")
    review = review or review_level is not None
    if mode == "team" and review:
        raise ValueError("Use --mode check to request an independent review.")
    if kind == "tiny" and not worker and mode == "auto":
        if not review:
            return {"action": "direct"}
        if not author:
            raise ValueError("리뷰 대상의 구현 모델을 --author 또는 --worker로 지정하세요.")
    serious = kind in ("risk", "complex")
    worker = worker or {"risk": "astra", "complex": "fable", "docs": "neon"}.get(kind, "sol")
    if worker == "neon" and (kind != "docs" or level):
        raise ValueError("Neon은 문서 전용이며 추론 설정은 제공사에 맡깁니다.")
    if serious and worker in ("sol", "sonnet"):
        raise ValueError("설계와 고위험 판단은 리드가 맡고 확정된 부분만 별도로 배정하세요.")
    effort = None if worker == "neon" else level or LEVELS[kind] or "low"
    result = {"action": "lead" if serious else "implement",
              "target": target(worker, effort),
              "isolation": "worktree" if git and not serious else "shared",
              "builder_isolation": "worktree" if git else "shared"}
    result["max_parallel_builders"] = min(pieces, 4) if git else 1
    if mode == "check" or (mode == "auto" and (review or serious)):
        author = author or worker
        codex = MODELS[author][0] == "codex"
        reviewer = ("fable" if codex else "astra") if serious else ("sonnet" if codex else "sol")
        result["review"] = {"role": "review", "runtimeMode": "approval-required",
                            "isolation": "shared", "author": author,
                            "target": target(reviewer, review_level or ("high" if serious else "medium"))}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=LEVELS)
    parser.add_argument("--mode", choices=("auto", "team", "check"), default="auto")
    parser.add_argument("--pieces", type=int, default=1, help="independent implementation tasks")
    parser.add_argument("--worker", choices=MODELS)
    parser.add_argument("--author", choices=MODELS, help="actual author of the changes under review")
    levels = ("low", "medium", "high", "xhigh")
    parser.add_argument("--level", choices=levels)
    parser.add_argument("--review-level", choices=levels, help="request review with independent effort")
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--git", action="store_true", help="builder has an isolated Git checkout")
    try:
        print(json.dumps(route(**vars(parser.parse_args())), indent=2))
    except ValueError as error:
        parser.error(str(error))
