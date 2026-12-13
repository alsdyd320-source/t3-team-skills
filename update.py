"""Install the latest stable tag, or a specific vX.Y.Z tag, from origin."""
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
# These would make every command below act on some other repository.
ENV = {k: v for k, v in os.environ.items() if k not in (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE")}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, env=ENV, text=True).strip()


def main():
    if len(sys.argv) > 2:
        sys.exit("Usage: python update.py [v1.0.0]")
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=ROOT, env=ENV,
                         capture_output=True, text=True)
    if top.returncode or Path(top.stdout.strip()).resolve() != ROOT:
        sys.exit("이 폴더는 독립된 Git 체크아웃이 아닙니다(ZIP 다운로드이거나 다른 저장소 안에 있습니다). "
                 "git clone으로 받은 폴더에서 실행하세요.")
    if git("status", "--porcelain"):
        sys.exit("로컬 변경을 보존하기 위해 중단합니다. 변경 내용을 먼저 확인하세요.")
    refs = git("ls-remote", "--refs", "--tags", "origin").splitlines()
    versions = {}
    for line in refs:
        sha, ref = line.split()
        tag = ref.removeprefix("refs/tags/")
        if re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
            versions[tag] = sha
    if not versions:
        sys.exit("origin에 안정 버전 태그가 없습니다.")
    tag = sys.argv[1] if len(sys.argv) == 2 else max(
        versions, key=lambda t: tuple(map(int, t[1:].split("."))))
    if tag not in versions:
        sys.exit(f"지원되지 않는 버전입니다. {tag}")
    git("fetch", "--no-tags", "origin", f"refs/tags/{tag}:refs/tags/{tag}")
    if git("rev-parse", f"refs/tags/{tag}") != versions[tag]:
        sys.exit("태그가 변경되었습니다. 업데이트를 중단합니다.")
    base = git("rev-parse", "HEAD")
    branch = git("branch", "--show-current")
    git("switch", "--detach", f"refs/tags/{tag}")
    try:
        if "v" + (ROOT / "VERSION").read_text().strip() != tag:
            sys.exit("태그와 패키지 버전이 다릅니다.")
        subprocess.run([sys.executable, "-B", "install.py"], cwd=ROOT, check=True)
    except BaseException:
        git("switch", branch) if branch else git("switch", "--detach", base)
        raise
    sys.stdout.reconfigure(errors="backslashreplace")  # consoles that cannot show Korean
    print("설치 완료", tag)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
