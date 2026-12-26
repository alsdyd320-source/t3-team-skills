# T3 Team Skills

T3 Code에서 **작업 위임**과 **작업 위임 + 독립 리뷰**를 선택하고, 필요하면 **시각 비평과 화면 결과의 독립 확인**을 따로 추가한다. 이 저장소는 호스트 컴퓨터에 설치하는 세 스킬과 세션 관리 도구를 담고 있다. 같은 T3 서버에 다른 기기로 접속할 때는 서버에 한 번만 설치한다.

## 다른 PC에 설치

Git과 Python 3.10 이상이 필요하다. 공개 저장소라서 GitHub 로그인 없이 받을 수 있다. 업데이트 기능을 쓰려면 ZIP 다운로드가 아니라 아래처럼 `git clone`으로 받는다. T3 Code와 모델 제공사 로그인은 해당 PC에서 별도로 준비한다.

**Linux / macOS**

```bash
git clone --branch v1.9.0 https://github.com/alsdyd320-source/t3-team-skills.git
cd t3-team-skills
python3 install.py
python3 install.py doctor
```

**Windows PowerShell**에서는 Python 3 런처 `py`를 사용한다.

```powershell
git clone --branch v1.9.0 https://github.com/alsdyd320-source/t3-team-skills.git
Set-Location t3-team-skills
py -3 install.py
py -3 install.py doctor
```

설치 후 [T3 입력창 안내](https://t3.codes/docs/composer)에 따라 명령 팔레트에서 **Restart agent session**을 실행하고 입력창에서 `$t3-team`을 검색한다. Linux와 Windows에서 자동 테스트를 실행한다. Windows와 macOS의 실제 T3 연동은 아직 검증하지 않았다.

### 설치 대상과 보존 범위

- 기본은 Codex와 Claude 둘 다다. 하나만 사용한다면 **첫 설치**에 `--provider codex` 또는 `--provider claude`를 붙인다.
- Codex는 `CODEX_HOME` 또는 `~/.codex`, Claude는 `CLAUDE_CONFIG_DIR` 또는 `~/.claude` 아래에 설치한다. T3 Providers에 별도 홈을 지정했다면 첫 설치 전에 해당 환경 변수를 설정한다. 이후에는 로컬 설치 기록의 경로를 재사용한다. 환경 변수가 설치 대상이나 기록에 없는 폴더를 가리키면 install과 doctor가 멈추고 추가하는 방법을 알려 준다. 여러 계정에 설치하는 방법은 아래 **여러 계정**을 본다.
- 각 홈의 skills 폴더에 세 스킬을 복사하고 AGENTS.md 또는 CLAUDE.md에서 표시된 관리 영역만 갱신한다. 기존 개인 지침은 보존한다. 수정된 스킬 파일과 충돌하면 설치를 멈춘다. 원래의 동일한 수동 설치본은 첫 설치 때 관리 대상으로 등록된다. 지침 파일에 표시 없이 들어 있던 동일한 팀 지침 사본은 관리 영역으로 합친다. 지침의 한 줄 이상이 그대로 남은 수동 사본이나 여러 개의 사본이 있으면 아무것도 바꾸지 않고 설치를 멈추므로 해당 구역을 직접 지운 뒤 다시 실행한다. 모든 줄을 고쳐 쓴 사본은 감지하지 못한다. 스킬 파일은 `~/.local/share/t3-team`과 각 홈의 skills 폴더 안에서만 쓰고 지운다. skills 폴더에서는 설치 기록에 있더라도 SKILL.md와 openai.yaml이 아닌 파일은 지우지 않고 멈춘다. 내용이 현재 버전의 스킬 파일과 완전히 같은 파일은 설치 기록과 달라도 설치본으로 본다. 다른 계정이 남는 부분 제거에서는 제거할 계정의 파일이 기록된 해시와 같을 때만 지운다. 설치 후 계정 폴더를 옮기거나 링크로 바꿔 기록된 두 계정이 같은 폴더가 되면, 그 폴더의 지침 파일은 관리 영역만 빼고 빈 파일이나 줄바꿈은 남긴다. 개별 스킬 폴더가 그 밖을 가리키는 심볼릭 링크이면 멈춘다. 제거하면 지침 파일은 설치 전 상태(없음, 빈 파일, 끝 줄바꿈 유무)로 돌아간다. v1.0.1 이하로 설치했거나 설치 후 v1.0.1 이하로 복귀한 적이 있는 파일은 줄바꿈 하나나 빈 파일이 남을 수 있다. 설치기가 만들었다는 기록이 없는 지침 파일은 비어도 지우지 않는다.
- 실행 파일과 설치 기록은 `~/.local/share/t3-team`, 대화별 모드 값은 `~/.local/state/t3-team`, 시각 비평의 켜짐 상태는 `~/.local/state/t3-team-visual`에 저장한다. 로그인 정보, 프로젝트 코드, 대화 기록을 동기화하지 않는다. 별도 저장소의 TEAM.md, 검증 액션, T3 제공사 설정은 변경하지 않는다.
- PowerShell 설치에서는 Python 명령을 해당 환경에 맞춰 기록한다. Python 3 표준 라이브러리만 사용하며 실행 중인 서비스를 재시작하지 않는다.

### 여러 계정

Codex나 Claude 계정 폴더가 여러 개면 `--codex-home`, `--claude-home`을 반복해서 준다. Windows는 `python3` 대신 `py -3`를 쓴다.

| 명령 | 동작 |
| --- | --- |
| `python3 install.py --codex-home ~/.codex/accounts/a --codex-home ~/.codex/accounts/b` | 최초 설치: 두 Codex 계정과 기본 Claude 홈에 설치 |
| `python3 install.py --codex-home ~/.codex/accounts/c` | 이미 설치한 뒤: 계정 하나 추가 |
| `python3 install.py` | 기록된 모든 계정 갱신 |
| `python3 install.py uninstall --codex-home ~/.codex/accounts/c` | 그 계정에서만 제거. 남은 계정은 현재 체크아웃 버전으로 다시 맞춘다 |

`update.py`와 `doctor`는 기록된 모든 계정에 적용된다. 한 제공사에 계정이 둘 이상이면 v1.0.x로 복귀하기 전에 `uninstall --codex-home`이나 `uninstall --claude-home`으로 제공사당 하나로 줄인다. 남는 계정의 스킬 폴더가 제거할 계정의 skills 폴더를 가리키는 링크이면 제거를 멈춘다. 계정들이 지침 파일(AGENTS.md, CLAUDE.md)을 심볼릭 링크로 공유하면 설치를 멈춘다. skills 폴더 공유는 된다.

## 개인 설정

`~/.config/t3-team/config.json`을 직접 만들어 배정 기준을 바꾼다. 설치와 업데이트, 제거는 이 파일을 건드리지 않는다. 모든 키는 선택 사항이며 잘못된 값이 있으면 배정 명령이 이유를 알리고 멈춘다.

```json
{
  "max_parallel_builders": 4,
  "max_review_rounds": 3,
  "providers": ["codex", "claudeAgent", "antigravity"],
  "models": {"sol": "gpt-6.2-sol"},
  "auto_update_models": true,
  "neon_min_remaining": {"5h": 20, "weekly": 5}
}
```

| 키 | 의미 |
| --- | --- |
| `max_parallel_builders` | 동시에 구현하는 빌더 상한. 기존 설정 1~8을 읽으며 실제 상한은 4명이다. `--show-config`의 `effective_max_parallel_builders`로 확인한다. |
| `max_review_rounds` | 독립 리뷰 최대 횟수. 1~5, 기본 3 |
| `providers` | 사용할 제공사. 구독하지 않는 제공사를 빼면 그 모델은 추천하지 않는다 |
| `models` | 역할(`sol`, `astra`, `sonnet`, `opus`, `fable`, `neon`)별 모델 ID 고정. 적은 역할은 자동 선택에서 빠진다 |
| `auto_update_models` | `--catalog`로 받은 목록에서 최신 정식 버전을 고를지 여부. 기본 `true`, `false`면 내장 ID와 `models`만 쓴다 |
| `neon_min_remaining` | 시각 비평을 Neon에게 맡기는 데 필요한 잔여 한도(%). 5시간 한도 기본 20, 주간 한도 기본 5. 하나라도 이보다 적으면 대체 모델을 쓴다. v1.8.0 이하로 복귀할 때는 이 키를 지운다 |

### 모델 버전 자동 선택

새 모델이 나와도 스킬을 다시 배포할 필요가 없다. 리드가 T3 지원 목록에서 본 ID를 `--catalog`에 `제공사:모델ID`로 넘기면 역할마다 같은 계열의 가장 높은 정식 버전을 쓴다.

```bash
python3 ~/.local/share/t3-team/route.py feature --lead astra --catalog claudeAgent:claude-sonnet-5-5,claudeAgent:claude-sonnet-5-6
```

- `claude-opus-5-6-preview`, `gemini-4-neon-high`처럼 접미사나 날짜가 붙은 ID와 다른 제공사의 같은 이름은 고르지 않는다.
- 목록을 기준으로 삼는다. 목록의 그 계열이 모두 내장 기본보다 낮은 버전이면 그중 가장 높은 것을 쓴다.
- 목록에 그 계열이 없으면 내장 기본 ID를 그대로 둔다. 목록이 축약됐을 수 있으므로 사용 불가로 보지 않는다.
- 내장 기본값과 다른 ID를 고르면 출력의 `model_updates`에 이전 ID와 새 ID가 나온다. `--show-config --catalog ...`는 역할별 출처(`pinned`, `catalog`, `bundled`)를 보여 준다.
- 명령은 오프라인이다. 목록 조회, 새 모델의 추론 옵션 확인, 실제 실행 모델 대조는 리드가 한다. 리드 모델은 바꾸지 않는다.

일반 작업에서 Codex나 Claude 한쪽만 켜면 다른 계열의 독립 리뷰를 할 수 없으므로 같은 계열의 다른 모델이 검토하고 결과 보고에 그 사실이 표시된다. 두 모델 ID를 같은 값으로 바꿔 두었다면 같은 모델이 검토한다. `antigravity`만 켜면 검토자가 없어 리뷰 추천이 실패한다. `python3 ~/.local/share/t3-team/route.py --show-config`로 적용된 값을 확인한다.

## 사용법

원하는 프로젝트의 T3 대화에서 사용한다. 개별 작업의 모델과 추론 수준은 리드가 결정한다. 가용 모델, 권한, 저장소 규칙이 우선한다. T3의 위임 도구와 지원 모델이 필요하다.

| 입력 | 동작 |
| --- | --- |
| `$t3-team 필터 테스트를 추가해 줘` | 이번 작업을 위임하고 기본 검사 |
| `$t3-team-check 검색을 수정해 줘` | 이번 작업에 독립 리뷰까지 추가 |
| `$t3-team on` | 현재 대화에서 위임 유지 |
| `$t3-team-check on` | 현재 대화에서 위임과 독립 리뷰 유지 |
| `$t3-team status` | 현재 대화의 저장 상태 확인 |
| `$t3-team off` | 현재 대화의 유지 모드 해제 |
| `$t3-team-visual 카드 화면을 다듬어 줘` | 이번 작업에 시각 비평과 독립 확인 추가 |
| `$t3-team-visual on` · `off` · `status` | 현재 대화의 시각 비평과 독립 확인만 켜기, 끄기, 확인 |

일회성 요청은 기존 유지 모드를 바꾸지 않는다. 스킬은 T3의 대화 ID를 이용하고 지침에 따라 모델이 위임한다. 모델 변경이나 대화 압축 후에는 status로 확인한다. 독립된 Git 작업의 빌더 상한은 기본 4명이고, 공유 작업 폴더는 한 번에 한 명만 수정한다. 지원되지 않는 모델은 자동 대체하지 않는다. 예외는 시각 비평의 Neon뿐이다. Grok Bot은 사용하지 않는다.

대화를 연 모델이 설계, 고위험 판단, 통합과 최종 검증을 맡는다. 배정 도구는 현재 대화의 모델을 바꾸지 않는다. 리드는 자기 모델을 `--lead`로 전달한다. 생략하면 Astra를 기준으로 추천한다.

| 리드 계열 | 반복 작업과 일반 구현 | 여러 모듈 설계와 고위험 판단 | 리드가 작성한 고위험 변경의 독립 검토 |
| --- | --- | --- | --- |
| Codex (Astra, Sol) | Sonnet | Astra | Fable 또는 Opus |
| Claude (Fable, Opus, Sonnet) | Sol | Fable (리드가 Opus면 Opus) | Astra |

### 시각 비평과 독립 확인

`$t3-team-visual`은 3D, 이미지, UI처럼 눈으로 평가하는 결과물에만 쓰는 추가 단계다. 기본은 꺼져 있고 `t3-team`, `t3-team-check`와 서로 켜거나 끄지 않는다. 독립 리뷰는 코드에서 결함과 회귀를 찾고, 시각 비평은 보기에 자연스러운지를 묻고, 독립 확인은 화면에 나온 최종 결과를 다른 모델이 직접 찍어서 본다. 서로 대신하지 않는다.

- 구현 → 비평 → 수정 → 같은 구도로 재비평 → 독립 확인 → 검사 순서다. check 모드가 함께 켜져 있으면 마지막에 독립 리뷰를 한다. 비평은 작업당 기본 두 번까지다.
- 비평자는 Neon(Antigravity의 `gemini-4-neon`)이다. 작업에 필요한 이미지를 이 제공사로 보낸다. 리드의 결론과 측정 수치는 보내지 않고, 합격 기준이 맞는지도 함께 묻는다.
- Neon의 구독이 끝났거나 사용량이 부족하면 그 한 번을 다른 모델이 맡는다. 아래 **Neon을 쓸 수 없을 때**를 본다.
- 비평은 자문이다. 원인은 리드가 따로 확인하고, 사용자가 정한 기준과 충돌하면 사용자에게 묻는다.
- 비평은 리드가 고른 이미지에 대한 의견이라서, 리드가 보여 주지 않았거나 보고도 지나친 것은 걸러지지 않는다. 그래서 고친 뒤의 최종 상태를 작성자와 다른 계열의 새 에이전트(독립 리뷰와 같은 기준으로 고른다)가 **직접 실행하고 찍어서** 확인한다. 리드의 이미지, 결론, 수치, 비평 내용은 넘기지 않고 사용자의 요청 원문과 예시, 실행·촬영 방법만 넘긴다.
- 확인자는 닿거나 겹치는 곳마다 그 부분만 크게 찍어, 앞뒤 관계와 뚫림·뜸·잘림을 곳마다 따지고 사용자의 예시와 요소별로 대조한다. 보고 원문은 요약 없이 사용자에게 전한다. 뚫림이나 겹침처럼 셀 수 있는 결함은 테스트나 측정으로 옮긴다. 작성자만 본 상태는 확인된 것으로 보고하지 않는다.
- 독립 확인은 확인자가 프로젝트를 직접 실행하므로 비평보다 사용량이 많다. 최종 상태에 한 번, 고친 뒤 한 번까지다. 절차는 [core/visual.md](core/visual.md)에 있다.

#### Neon을 쓸 수 없을 때

리드는 Neon에게 맡기기 직전마다 아래 명령으로 맡길 모델을 정한다. 명령은 Antigravity CLI의 `agy models`와 `agy usage --json`을 읽기만 하고 에이전트를 호출하지 않는다.

```bash
python3 ~/.local/share/t3-team/critic.py --author opus
```

| 상황 | 맡는 모델 |
| --- | --- |
| Neon이 계정의 모델 목록에 있고 한도가 충분함 | Neon |
| 한도가 `neon_min_remaining`보다 적음 | 이번 한 번만 대체 모델. 한도가 차면 다시 Neon |
| 구독 종료, 로그아웃, `agy` 없음, 조회 실패 | 대체 모델 |
| Neon이 답하기 전에 멈춤(`--neon-failed`) | 대체 모델이 처음부터 다시 |
| 대체할 다른 계열도 없음 | 시각 단계를 멈추고 알림 |

- 대체 모델은 결과물을 만든 모델이 Claude 계열이면 Astra, Codex 계열이면 Opus(없으면 Fable)다. 만든 쪽과 같은 계열은 고르지 않는다.
- Neon을 쓸 수 있다고 확인될 때만 Neon을 고른다. 어느 쪽이든 실제로 쓴 모델과 이유를 보고한다.
- 대체 모델의 남은 한도는 조회하지 않는다. 실행에 실패하면 멈추고 알린다.
- 구독을 해지했다면 개인 설정의 `providers`에서 `antigravity`를 빼면 조회 없이 바로 대체 모델을 쓴다. 문서 작성에도 Neon을 추천하지 않는다.

### 한쪽 사용량 아끼기

GPT나 Claude 중 한쪽 한도가 부족하면 요청에 "GPT 아껴줘"나 "Claude 아껴줘"를 덧붙인다. 리드는 추천 명령에 `--save gpt` 또는 `--save claude`를 붙인다.

```bash
python3 ~/.local/share/t3-team/route.py feature --mode check --lead opus --save gpt
```

| | `--save gpt` | `--save claude` |
| --- | --- | --- |
| 반복·일반 구현 | Sonnet | Sol |
| 복잡한 구현(`build`) | Opus | Astra |
| 일반 구현의 리뷰 | Sol medium | Sonnet medium |
| 복잡한 구현의 리뷰 | Astra high | Opus high |

- 독립 리뷰는 생략하거나 수준을 낮추지 않는다. 설계·고위험 판단, 직접 지정한 작업자와 검토자도 바꾸지 않는다.
- 리드가 직접 처리하는 작은 작업(`tiny`)은 아끼려는 쪽 리드라도 그대로 리드가 맡는다.
- Neon이 쓴 문서는 어느 쪽이 검토해도 교차 리뷰이므로 여유 있는 쪽을 먼저 고른다.
- 다른 계열을 쓸 수 없으면 아끼려던 계열을 그대로 추천한다. 금지가 아니라 우선순위다.
- 긴 대화에서는 리드가 토큰을 가장 많이 쓴다. 출력의 `saving.lead_uses_saved_provider`가 `true`이면 여유 있는 쪽 모델로 새 대화를 여는 편이 효과가 크다.
- 한도는 자주 바뀌므로 설정에 저장하지 않는다. 명령은 잔여 한도를 조회하지 않는다.

기존 변경의 검토자만 추천받으려면 `python3 ~/.local/share/t3-team/route.py tiny --review-only --author sol`을 쓴다. 실제 작성자는 필수이며 빌더용 `--git`, `--pieces`, `--worker`, `--level`은 함께 쓸 수 없다. 고위험 작업의 교차 검토가 불가능하면 `review.blocked`가 참이다. 이때 리드는 완료를 보류한다. 후보가 전혀 없으면 검토 대상 모델도 출력되지 않는다.

예를 들어 `python3 ~/.local/share/t3-team/route.py risk --lead astra --git`은 Astra high와 검토자 Fable high를 추천한다. `--worker`는 작업자를 직접 지정한다. 실제 작성자가 다르면 `--author`를 지정해 그 작성자를 기준으로 검토자를 고른다.

### 복잡한 구현과 모델 선택

설계가 확정된 리팩터링은 `build`, 설계 판단은 `complex`, 고위험 판단은 `risk`로 구분한다. `build`는 Codex 리드일 때 Opus, Claude 리드일 때 Astra를 먼저 고려한다. 리드가 구현 난이도와 회귀 위험을 따로 판단하고 최종 보고에 모델과 추론 수준을 선택한 이유를 적는다.

```bash
python3 ~/.local/share/t3-team/route.py build --mode check --lead astra --git --available-models astra,opus,sol --level medium --review-level high --explain
python3 ~/.local/share/t3-team/route.py build --review-only --author astra --reviewer opus --available-models opus
```

`--available-models`는 T3에서 확인한 역할 이름을 쉼표로 구분해 전달한다. 제공사와 실제 모델 ID 및 지원 옵션은 리드가 확인한다. 목록을 생략하면 설정에만 의존한다. 도구는 구독 잔량을 조회하거나 모델을 직접 호출하지 않는다.

### 구현자 답변과 Neon 자문

독립 검토에서 지적이 나오면 구현자가 한 번 답할 기회를 갖는다. 리드가 실제 요구와 테스트로도 결론을 내리지 못한 중요 쟁점만 중재한다. 예를 들어 Opus의 구현과 Astra의 설계 검토가 충돌한 경우 아래처럼 다음 조치를 확인한다.

```bash
python3 ~/.local/share/t3-team/route.py dispute --author opus --reviewer astra --issue architecture --response contest --evidence inconclusive --available-models neon
python3 ~/.local/share/t3-team/route.py verify --author opus --scope requirements --available-models neon
```

`verify`는 요구사항, 설계, 문서에 대한 추가 자문이다. 두 명령 모두 상태를 저장하지 않는다. 리드는 [위임 절차](core/workflow.md)에 따라 같은 쟁점의 중재 요청은 한 번으로 제한하고, 이미 중재한 쟁점은 `dispute`에서만 `--mediated`를 지정한다. 두 명령 모두 Neon이 공동 작성이나 검토에 참여했다면 `--neon-involved`를 지정한다. 자문에는 Antigravity의 `gemini-4-neon` 또는 `--catalog`의 목록에서 고른 같은 계열 정식 버전만 허용한다. 개인 설정으로 고정한 다른 ID는 제외한다. 자문이 불가능하면 리드에게 돌리고, 중대·보안·데이터 쟁점이 해결될 때까지 완료를 보류한다. 자문은 독립 리뷰를 대체하지 않는다.

## 업데이트와 복구

설치한 폴더를 보관한다. 업데이트 전에는 [릴리스 내역](https://github.com/alsdyd320-source/t3-team-skills/releases)을 확인한다. 아래 명령은 Linux 기준이다. Windows는 `python3` 대신 `py -3`를 사용한다.

| 명령 | 동작 |
| --- | --- |
| `python3 install.py version` | 체크아웃 버전과 설치 버전 표시 |
| `python3 update.py` | origin에서 가장 높은 정식 v숫자.숫자.숫자 태그를 가져와 설치 |
| `python3 update.py v1.0.0` | 지정한 태그로 복귀 또는 버전 선택 |
| `python3 install.py doctor` | 테스트를 실행하고 설치 파일과 체크아웃 비교 |
| `python3 install.py uninstall` | 설치 파일과 관리 지침 영역 제거. 대화별 저장 상태와 개인 설정은 유지 |

업데이트는 `git clone`으로 받은 독립 체크아웃에서만 동작한다. ZIP으로 받았거나 다른 Git 저장소 안에 풀어 둔 폴더에서는 아무것도 바꾸지 않고 멈춘다. 로컬 변경이 있으면 멈추며 설치용 체크아웃을 태그로 전환한다. 이전 버전으로 복귀하면 새 버전만 설치했던 파일을 지우되, 사용자가 수정한 파일이 있으면 멈춘다(복귀 대상이 v1.0.1 이상일 때). 설치 전 기능 테스트를 실행하고, 쓰기 오류가 발생하면 이번에 바꾼 파일을 원상 복구하고, 복구하지 못한 파일이 있으면 경로를 출력한다. 끊어진 심볼릭 링크 때문에 지정한 경로로는 닿지 않는 기존 파일은 건드리지 않고 멈춘다. 실패한 설치가 새로 만든 빈 폴더는 남을 수 있다. 사용자가 수정한 파일은 먼저 별도 보관한다. 업그레이드 후 에이전트 세션을 다시 시작한다. 신뢰할 수 있는 origin에서만 실행한다. 자동 백그라운드 업데이트는 사용하지 않는다.

## 유지보수

`python3 -B check_install.py`로 설치본의 파일 누락, 내용 차이, 중복 지침을 한 번에 확인한다.

설치용 복제본과 별도로 개발용 main 브랜치에서 코드를 수정한다. `skills/`는 스킬 정의, `core/`는 세션 상태와 모델 배정, 시각 비평, 공통 지침 및 기능 테스트의 원본이다. 다른 프로젝트로 복사한 파일은 별도로 관리한다.

```bash
python3 -B -m unittest discover -s core
python3 -B test_install.py
```

버전과 변경 기록을 갱신한 후 검증한 커밋에 VERSION과 일치하는 vX.Y.Z 태그를 붙인다. 공개된 태그는 이동하지 않는다. main에만 올린 변경은 설치용 update.py에 반영되지 않는다. 푸시하면 GitHub Actions가 Linux와 Windows에서 같은 테스트를 실행한다.

## 라이선스

[MIT](LICENSE)
