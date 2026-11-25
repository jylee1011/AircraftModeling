# Aircraft Exterior Skills

도면·사진·CAD 또는 메시에서 항공기 외피의 주요 구획을 찾고 검증합니다. 등록된 외피를 Autodesk Fusion 360의 편집 가능한 Form으로 재현하고, 저장 후 다시 연 모델에서 구획과 접합을 확인합니다.

| 스킬 | 역할 |
| --- | --- |
| [`aircraft-exterior-reconstruction`](skills/aircraft-exterior-reconstruction/SKILL.md) | 기준 자료를 맞추고 주요 외피 구획을 나눕니다. 실루엣, 경계, 면 누락과 중복을 검증하고 OBJ 검토 화면을 만듭니다. |
| [`fusion-exterior-form`](skills/fusion-exterior-form/SKILL.md) | 등록된 외피에 맞춰 T-Spline 제어망을 만들고 구획을 Fusion 면에 이전합니다. F3D를 다시 열어 편집 가능 여부와 면·경계를 검사합니다. |
| [`rc-airframe-solids`](skills/rc-airframe-solids/SKILL.md) | 외피를 RC 제작·조립 단위로 분류하고 부품별 솔리드, 안착면, 가동 간극을 검증합니다. |

## 설치

Codex에서 쓰려면 `skills/` 아래의 스킬 폴더를 사용자 스킬 디렉터리(`$HOME/.codex/skills/`)에 나란히 복사합니다. 명령줄에서는 설치 없이 이 저장소의 스크립트를 실행할 수 있습니다. Python 3.10 이상이 필요하며, Fusion 모델 생성에는 Windows에서 실행 중인 Autodesk Fusion과 로컬 MCP가 필요합니다.

## 기존 사례 재현

명령은 이 저장소의 루트에서 실행합니다. `$workspace`에는 기존 `AircraftModeling_Fusion360` 작업공간을 지정합니다. 이 Git 저장소는 스킬과 실행 도구를 담고, 기종별 원본 자료와 등록 데이터는 `--workspace` 인수로 받습니다.

```powershell
$workspace = (Resolve-Path ..).Path  # 이 저장소가 기존 작업공간 바로 아래 있을 때
python skills/aircraft-exterior-reconstruction/scripts/replay.py --workspace $workspace --output outputs/exterior --case all
```

`outputs/exterior/review.html`에서 A-4F 기본 외피, C172P 후방·전체 외형 시험본, J 35F 전체 외형 시험본의 분할과 검증 결과를 확인합니다. 기종별 범위와 대조군은 [외피 재현 절차](skills/aircraft-exterior-reconstruction/references/replay.md)를 참고하세요.

```powershell
python skills/fusion-exterior-form/scripts/prepare_c172p.py --workspace $workspace --plan outputs/c172p-plan.json
& ./skills/fusion-exterior-form/scripts/invoke-fusion.ps1 -Plan outputs/c172p-plan.json -Output outputs/c172p-form -Trial Full
python skills/fusion-exterior-form/scripts/review.py --run outputs/c172p-form
```

`outputs/c172p-form`에 편집 가능한 `exterior-form.f3d`, `validation.json`, 네 방향 PNG와 `review.html`이 생성됩니다. 재실행할 때는 새 출력 경로를 지정합니다. A-4F Form 재현과 의도적으로 틈이나 과분할을 넣는 검사는 [Fusion 재현 절차](skills/fusion-exterior-form/references/native-replay.md)를 참고하세요.
