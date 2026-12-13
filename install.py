"""Install the two T3 team skills for the local user. Python 3.10+, stdlib only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text().strip()
HOME = Path.home()
DATA = HOME / ".local/share/t3-team"
MANIFEST = DATA / "install.json"
START = b"<!-- t3-team-skills begin -->"
END = b"<!-- t3-team-skills end -->"
SKILLS = ("t3-team", "t3-team-check")
ENV = {"codex": ("CODEX_HOME", ".codex"), "claude": ("CLAUDE_CONFIG_DIR", ".claude")}


def source(name):
    content = (ROOT / name).read_text(encoding="utf-8")
    if os.name == "nt" and name.endswith(".md"):
        # PowerShell does not expand a leading tilde in native command arguments.
        content = re.sub(r"python3 -I ~/(\.local/share/t3-team/\w+\.py)",
                         r'py -3 -I "$HOME/\1"', content)
    return content.encode()


def files(homes):
    for name in ("session.py", "route.py", "workflow.md"):
        yield DATA / name, source("core/" + name), False
    for provider, path in homes.items():
        base = Path(path)
        for skill in SKILLS:
            folder = "skills/" + skill + "/"
            yield base / folder / "SKILL.md", source(folder + "SKILL.md"), False
            if provider == "codex":
                name = folder + "agents/openai.yaml"
                yield base / name, source(name), False
        instructions = "AGENTS.md" if provider == "codex" else "CLAUDE.md"
        yield base / instructions, source("core/session-rules.md"), True


def digest(content):
    return hashlib.sha256(content).hexdigest()


def read(path):
    if path.is_symlink():
        raise ValueError(f"심볼릭 링크 대상은 자동 변경하지 않습니다. {path}")
    return path.read_bytes() if path.exists() else None


def reach(path):
    """Real location of path, refused when the given spelling cannot reach it."""
    real = path.resolve()
    # Past a broken link, ".." resolves to a place that the given spelling does not lead to.
    if os.path.exists(path) != os.path.exists(real):
        raise ValueError(f"끊어진 링크가 있는 경로라서 중단합니다. {path}")
    return real


def locate(path):
    """Real location of a file. Reads and writes both go through it, so they see one file."""
    if path.is_symlink():
        raise ValueError(f"심볼릭 링크 대상은 자동 변경하지 않습니다. {path}")
    return reach(path)


def write(path, content, mode=None):
    """path comes from locate(): tempfile would collapse "link/.." without following the link.
    Without mode, an existing file keeps its own permissions."""
    if content is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(content)  # inside try: a failed write must not leave a partial copy
        if mode is None and path.exists():
            mode = stat.S_IMODE(path.stat().st_mode)
        if mode is not None:
            temp.chmod(mode)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def eol(data, i):
    """Index just after one line break at i, or i if there is none."""
    return i + (2 if data.startswith(b"\r\n", i) else 1 if data.startswith(b"\n", i) else 0)


def instructions(old, text, remove, padded=False):
    """Only edit the marked region. Fold a manual copy of the rules into it.
    padded: install put a line break before the region, so removal takes it back."""
    block = START + b"\n" + text.rstrip() + b"\n" + END + b"\n"
    marked = START in old or END in old
    s = e = len(old)
    if marked:
        if old.count(START) != 1 or old.count(END) != 1 or old.index(START) > old.index(END):
            raise ValueError("팀 지침의 시작과 끝 표시를 확인하세요.")
        s, e = old.index(START), eol(old, old.index(END) + len(END))
    if remove:
        if padded and marked and e == len(old):  # text added below still needs the line break
            return re.sub(rb"\r?\n\Z", b"", old[:s])
        # Text typed on the marker's own line must not run into what follows the region.
        glued = old[:s] and old[e:] and not old[:s].endswith((b"\n", b"\r"))
        return old[:s] + (b"\n" if glued else b"") + old[e:]
    body = text.strip()
    # A copy must occupy whole lines, or an edited sentence would be taken for ours and deleted.
    pattern = (b"(?m)^(?:" + b"|".join(map(re.escape, (body, body.replace(b"\n", b"\r\n"))))
               + rb")(?=\r?\n|\Z)")
    copies = [m for m in re.finditer(pattern, old) if m.end() <= s or m.start() >= e]
    if len(copies) != 1 and any(line in old[:s] + old[e:] for line in body.splitlines() if line):
        raise ValueError("표시 없는 팀 지침이 남아 있습니다. 수동 사본을 직접 지운 뒤 다시 실행하세요.")
    if copies:
        # Marked: drop the stray copy. Unmarked: swap it for an empty block filled below.
        a, z = copies[0].start(), eol(old, copies[0].end())
        empty = b"" if marked else START + b"\n" + END + b"\n"
        return instructions(old[:a] + empty + old[z:], text, remove)
    if marked:
        return old[:s] + block + old[e:]
    # After a lone CR, a bare LF would merge into CRLF and removal could not tell them apart.
    pad = b"" if not old or old.endswith(b"\n") else b"\r\n" if old.endswith(b"\r") else b"\n"
    return old + pad + block


def configure(action, homes, previous, rules):
    remove = action == "uninstall"
    changes, hashes, placed = {}, {}, {}
    # Compare real paths: the same file can be spelled through a symlinked home, and a
    # symlinked folder can lead outside the folders this installer owns.
    owned = [DATA.resolve()] + [(Path(home) / "skills").resolve() for home in homes.values()]
    manifest_at = locate(MANIFEST)
    recorded, current, kept = {}, {}, {manifest_at}
    spelled = {manifest_at: [MANIFEST]}  # every given path that must reach a written file
    for name, value in previous.items():
        if recorded.setdefault(Path(name).resolve(), value) != value:
            raise ValueError(f"설치 기록에 같은 파일의 해시가 서로 다르게 적혀 있어 중단합니다. {name}")

    def inside(path):
        real = locate(path)
        if real in kept or not any(real.is_relative_to(root) for root in owned):
            raise ValueError(f"관리 범위 밖의 경로라서 중단합니다. {path}")
        return real

    for path, content, shared in files(homes):
        real = locate(path) if shared else inside(path)  # before reading through a stray link
        spelled.setdefault(real, []).append(path)
        old = read(real)
        if shared:
            kept.add(real)
            before, record = old or b"", rules.get(str(path), {})
            new = instructions(before, content, remove, record.get("padded", False))
            if remove:
                if not new and (old is None or record.get("created", True)):
                    new = None
            elif START not in before:  # first insertion: note what uninstall has to undo
                record = {"created": old is None,
                          "padded": new.startswith((before + b"\n", before + b"\r\n"))}
            if record:
                placed[str(path)] = record
        else:
            if current.setdefault(real, content) != content:
                raise ValueError(f"서로 다른 파일이 같은 위치를 가리켜 중단합니다. {path}")
            if old is not None and old != content and digest(old) != recorded.get(real):
                raise ValueError(f"기존 파일을 보존하기 위해 중단합니다. {path}")
            new = None if remove else content
            hashes[str(path)] = digest(content)
        if old != new:
            changes[real] = (old, new)
    for name, expected in previous.items():
        path = Path(name)
        if path.resolve() in current:
            continue
        real = inside(path)
        spelled.setdefault(real, []).append(path)
        old = read(real)
        if old is None:
            continue
        if digest(old) != expected:
            raise ValueError(f"기존 파일을 보존하기 위해 중단합니다. {path}")
        changes[real] = (old, None)  # no longer installed by this checkout
    manifest = {"version": VERSION, "homes": homes, "hashes": hashes, "rules": placed}
    encoded = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
    saved = read(manifest_at)
    updated = None if remove else encoded
    if saved != updated:
        changes[manifest_at] = (saved, updated)
    if action == "doctor":
        if changes:
            raise ValueError("설치본과 체크아웃이 다릅니다. "
                             + ", ".join(str(spelled[real][0]) for real in changes))
        return

    applied, lost = [], []
    try:
        for real, (old, new) in changes.items():
            mode = None if old is None else stat.S_IMODE(real.stat().st_mode)
            write(real, new)
            applied.append((real, old, mode))
            for path in spelled[real]:  # each given spelling must reach what was written
                if read(path) != new:
                    raise OSError(f"설치 결과가 일치하지 않습니다. {path}")
    except BaseException:
        for real, old, mode in reversed(applied):
            try:
                write(real, old, mode)
            except OSError:
                lost.append(str(real))  # keep restoring the rest
        if lost:
            print("복구하지 못한 파일:", ", ".join(lost), file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "doctor", "version", "uninstall"),
                        default="install", nargs="?")
    parser.add_argument("--provider", choices=("both", "codex", "claude"))
    args = parser.parse_args()
    installed = json.loads(read(locate(MANIFEST)) or b"{}")
    if args.action == "version":
        print("checkout", VERSION, "installed", installed.get("version", "none"))
        return
    if not installed and args.action != "install":
        raise ValueError("설치 기록이 없습니다. 먼저 install.py를 실행하세요.")
    homes = installed.get("homes", {})
    if not homes:
        for key, (var, default) in ENV.items():
            if args.provider in (None, "both", key):
                homes[key] = str(reach(Path(os.environ.get(var) or HOME / default).expanduser()))
    elif args.provider and set(homes) != ({"codex", "claude"} if args.provider == "both" else {args.provider}):
        raise ValueError("대상 변경 전 기존 설치를 제거하세요.")
    elif args.action != "uninstall":
        for key, path in homes.items():
            var = ENV[key][0]
            now = os.environ.get(var)
            if now and Path(now).expanduser().resolve() != Path(path).resolve():
                raise ValueError(f"{key} 설치 경로가 바뀌었습니다. 기록: {path}, 현재 {var}: {now}. "
                                 f"기존 설치를 uninstall한 뒤 다시 install하거나 {var}를 해제하거나 원래 값으로 되돌리세요.")
    if args.action != "uninstall":
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "core"],
                       cwd=ROOT, check=True)
    configure(args.action, homes, installed.get("hashes", {}), installed.get("rules", {}))
    print(args.action, VERSION, "OK", ", ".join(homes))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
