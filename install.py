"""Install the T3 team skills for the local user. Python 3.10+, stdlib only."""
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
SKILLS = ("t3-team", "t3-team-check", "t3-team-visual")
ENV = {"codex": ("CODEX_HOME", ".codex"), "claude": ("CLAUDE_CONFIG_DIR", ".claude")}


def source(name):
    content = (ROOT / name).read_text(encoding="utf-8")
    if os.name == "nt" and name.endswith(".md"):
        # PowerShell does not expand a leading tilde in native command arguments.
        content = re.sub(r"python3 -I ~/(\.local/share/t3-team/\w+\.py)",
                         r'py -3 -I "$HOME/\1"', content)
    return content.encode()


def places(homes):
    """(provider, home) pairs of a manifest, which holds one path or a list for each provider."""
    for provider, paths in homes.items():
        for path in [paths] if isinstance(paths, str) else paths:
            yield provider, Path(path)


def pack(found):
    """The manifest form of {(provider, real path): home}. A lone home stays a string, the only
    form that v1.0.x can read."""
    homes = {}
    for (provider, _), home in found.items():
        homes.setdefault(provider, []).append(str(home))
    return {provider: paths if len(paths) > 1 else paths[0] for provider, paths in homes.items()}


def files(homes):
    for name in ("session.py", "route.py", "workflow.md", "visual.py", "critic.py", "visual.md"):
        yield DATA / name, source("core/" + name), False
    for provider, base in places(homes):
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


def base(path):
    """Real location of a home, refused behind a link that leads nowhere or ".." after a
    missing folder: what is installed at the place it resolves to stays out of reach through it."""
    path = path.expanduser()
    if any(part.is_symlink() and not part.exists() for part in (path, *path.parents)) or any(
            name == ".." and not Path(*path.parts[:at]).is_dir() for at, name in enumerate(path.parts)):
        raise ValueError(f"끊어진 링크나 없는 폴더를 거치는 경로라서 중단합니다. {path}")
    return reach(path)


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


def configure(action, homes, previous, rules, gone=None):
    """gone: homes that a partial uninstall takes out while homes stay installed. Their rules
    files lose the region here; their other files go the way of any file no longer installed."""
    gone = gone or {}
    changes, hashes, placed = {}, {}, {}
    # Compare real paths: the same file can be spelled through a symlinked home, and a
    # symlinked folder can lead outside the folders this installer owns.
    data = DATA.resolve()
    owned = [data] + [(home / "skills").resolve() for _, home in places(homes)]
    # Only for clearing out what a removed home held; the homes that stay cannot rely on it.
    cleared = owned + [(home / "skills").resolve() for _, home in places(gone)]
    manifest_at = locate(MANIFEST)
    recorded, current, kept = {}, {}, {manifest_at}
    spelled = {manifest_at: [MANIFEST]}  # every given path that must reach a written file
    for name, value in previous.items():
        if recorded.setdefault(Path(name).resolve(), value) != value:
            raise ValueError(f"설치 기록에 같은 파일의 해시가 서로 다르게 적혀 있어 중단합니다. {name}")

    def inside(path, roots=owned):
        real = locate(path)
        if real in kept or not any(real.is_relative_to(root) for root in roots):
            raise ValueError(f"관리 범위 밖의 경로라서 중단합니다. {path}")
        return real

    targets = [(*target, action == "uninstall") for target in files(homes)]
    targets += [(*target, True) for target in files(gone) if target[2]]
    for path, content, shared, remove in targets:
        real = locate(path) if shared else inside(path)  # before reading through a stray link
        if shared and real in kept:
            continue  # a home that stays already owns this rules file
        spelled.setdefault(real, []).append(path)
        old = read(real)
        if shared:
            kept.add(real)
            before, record = old or b"", rules.get(str(path), {})
            # Only a plain true in the record lets uninstall take away more than the region.
            new = instructions(before, content, remove, record.get("padded") is True)
            if remove:
                # Without a record that this installer created the file, an empty one stays.
                if not new and (old is None or old and record.get("created") is True):
                    new = None
            elif START not in before:  # first insertion: note what uninstall has to undo
                record = {"created": old is None,
                          "padded": new.startswith((before + b"\n", before + b"\r\n"))}
            if record and not remove:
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
        real = inside(path, cleared)
        # The record alone does not make a file ours: in a skills folder, which can be a link
        # to a folder with personal files, only the names this installer writes are cleared.
        if not real.is_relative_to(data) and real.name not in ("SKILL.md", "openai.yaml"):
            raise ValueError(f"관리 범위 밖의 경로라서 중단합니다. {path}")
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
    updated = None if action == "uninstall" else encoded
    if action == "doctor" and saved is not None:
        # The record spells its files through HOME as it was at install: compare real paths.
        real = {Path(name).resolve(): value for name, value in hashes.items()}
        if json.loads(saved) | {"hashes": recorded} == manifest | {"hashes": real}:
            updated = saved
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
    for key in ENV:
        parser.add_argument(f"--{key}-home", action="append", default=[], metavar="PATH",
                            help=f"{key} home to add, or to uninstall from; repeatable")
    args = parser.parse_args()
    installed = json.loads(read(locate(MANIFEST)) or b"{}")
    if args.action == "version":
        print("checkout", VERSION, "installed", installed.get("version", "none"))
        return
    if not installed and args.action != "install":
        raise ValueError("설치 기록이 없습니다. 먼저 install.py를 실행하세요.")
    given = {key: getattr(args, key + "_home") for key in ENV}
    if args.action == "doctor" and any(given.values()):
        raise ValueError("doctor는 기록된 모든 홈을 검사하므로 홈 경로를 받지 않습니다.")
    for key, paths in given.items():
        if paths and args.provider not in (None, "both", key):
            raise ValueError(f"--provider {args.provider}와 --{key}-home은 함께 쓸 수 없습니다.")
        if not all(paths):  # an unset shell variable would otherwise mean the current folder
            raise ValueError(f"--{key}-home 경로가 비어 있습니다.")
        given[key] = [base(Path(path)) for path in paths]
    before = list(places(installed.get("homes", {})))
    recorded = {key for key, _ in before}
    if installed and not before:  # the defaults of a first install would guess at what is there
        raise ValueError(f"설치 기록에 홈 목록이 없어 중단합니다. {MANIFEST}을 복구하거나, "
                         "지운 뒤 처음 설치할 때와 같은 방법으로 다시 설치하세요.")
    if not before:
        for key, (var, default) in ENV.items():
            if not given[key] and args.provider in (None, "both", key):
                given[key] = [base(Path(os.environ.get(var) or HOME / default))]
    elif args.provider and recorded != ({"codex", "claude"} if args.provider == "both" else {args.provider}):
        raise ValueError("대상 변경 전 기존 설치를 제거하세요.")
    found = {}  # (provider, real path): the home as recorded, so that no real home is listed twice
    merged = set()  # real homes that several recorded homes have come to share
    for key, home in before:
        real = home.resolve()
        if found.setdefault((key, real), home) != home:
            merged.add(real)
            found[key, real] = real  # not one of the spellings: any of them may be a link that goes away
    rules = installed.get("rules", {})
    if merged:  # no record says which of those homes the rules file there came from: keep what is in it
        rules = {name: record for name, record in rules.items()
                 if Path(name).parent.resolve() not in merged}
    asked = [(key, path) for key, paths in given.items() for path in paths]
    for pair in asked:
        if before and args.action == "uninstall" and pair not in found:
            raise ValueError(f"설치 기록에 없는 {pair[0]} 홈입니다. {pair[1]}")
        found.setdefault(pair, pair[1])
    if args.action != "uninstall":
        for key, (var, _) in ENV.items():
            now = os.environ.get(var)
            known = ", ".join(str(home) for (name, _), home in found.items() if name == key)
            if known and now and (key, base(Path(now))) not in found:
                raise ValueError(f"{key} 설치 경로가 바뀌었습니다. 설치 대상: {known}, 현재 {var}: {now}. "
                                 f'이 계정에도 설치하려면 install.py --{key}-home "{now}"로 추가하세요. '
                                 f"아니면 {var}를 해제하거나 기록된 경로로 되돌리세요.")
    left = {pair: home for pair, home in found.items() if pair not in asked}
    gone = None
    if args.action == "uninstall" and asked and left:
        # The homes that stay are installed again from this checkout, minus the asked ones.
        gone, found = pack({pair: found[pair] for pair in found if pair in asked}), left
    homes = pack(found)
    if args.action != "uninstall" or gone:
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "core"],
                       cwd=ROOT, check=True)
    configure("install" if gone else args.action, homes, installed.get("hashes", {}),
              rules, gone)
    print(args.action, VERSION, "OK", ", ".join(
        key if isinstance(paths, str) else f"{key} x{len(paths)}"
        for key, paths in (gone or homes).items()))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
