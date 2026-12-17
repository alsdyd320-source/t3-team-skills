"""Report all installed content differences without changing the installation."""
import json
import sys

from install import END, MANIFEST, START, files, locate


def check(homes):
    for path, expected, shared in files(homes):
        try:
            actual = locate(path).read_bytes()
        except (OSError, ValueError) as error:
            yield f"{path} — {error}"
            continue
        if shared:
            if (actual.count(START) != 1 or actual.count(END) != 1
                    or actual.index(START) > actual.index(END)):
                yield f"{path} — 세션 지침 시작·종료 표시를 한 쌍만 지정하세요"
                continue
            actual = actual.partition(START)[2].partition(END)[0].strip()
            expected = expected.strip()
        if actual != expected:
            yield f"{path} — 내용 불일치"


if __name__ == "__main__":
    try:
        homes = json.loads(locate(MANIFEST).read_bytes())["homes"]
        if not isinstance(homes, dict) or not homes:
            raise ValueError("설치 경로를 확인하세요")
        differences = list(check(homes))
    except (OSError, ValueError, TypeError, KeyError) as error:
        sys.exit(f"설치 확인 실패 — {error}")
    if differences:
        sys.exit("설치 확인 실패\n" + "\n".join(differences))
    print("설치본 일치")
