# Fusion Form 재현 절차

Windows에서 로컬 Fusion 360을 실행한다. T-Spline primitive 생성, TSM 데이터 읽기·쓰기와 `FormFeature.tSplineBodies`를 지원하는 API가 필요하다. 이 절차는 Fusion의 로컬 MCP 스크립트 실행을 사용한다. 포트는 `127.0.0.1:27182`다. 해당 도구가 막혀 있으면 Fusion의 Scripts and Add-ins에서 동일한 Python 빌더의 `build(plan_path, output_path, trial)`을 호출할 수 있다. 다른 문서를 수정하는 대신 새 문서와 새 로컬 산출물 경로를 사용한다.

아래 예시는 작업공간 루트가 현재 디렉터리인 경우다. 기본 `python` 실행기가 없는 Windows에서는 설치된 Python 3.10 이상 실행 경로를 사용한다. `invoke-fusion.ps1`의 파일 경로에는 설치한 스킬 폴더를 지정할 수 있다.

## A-4F 기본 동체

```powershell
python <스킬경로>/scripts/prepare_a4f.py --workspace . --plan <새-계획.json>
& <스킬경로>/scripts/invoke-fusion.ps1 -Plan <계획.json> -Output <새-시험폴더> -Trial Full
& <스킬경로>/scripts/invoke-fusion.ps1 -Plan <계획.json> -Output <새-대조군폴더> -Trial Gap
python <스킬경로>/scripts/review.py --run <시험폴더>
```

- `Full`에서 `validation.json`이 `pass`인지 확인한다. 재열기 후 Form을 편집 모드로 열 수 있고, T-Spline 바디와 구획·인접 관계, 외피 면과 배기구 열린 둘레가 보존돼야 한다. `review.html`은 재열기된 BRep에서 면과 실제 경계선을 추출해 그린다. 필요하면 `--renderer`로 외피 재구성 스킬의 `scripts/render_review.py` 위치를 지정한다. 그림에 모델과 구획 색상이 실제로 보이는지 확인한다. `exterior-form.f3d`를 변경한 뒤에는 분할 관계와 구획 속성을 다시 검사한다.
- `Gap`은 두 번째 Form의 축 방향 제어점을 0.5 mm 이동시킨다. 이 간극을 둔 실행은 이어붙이기·자유 경계 검사에서 `rejected`가 기대된다. `Shell`은 호스트 Form과 열린 둘레만 빠르게 진단하는 용도다. 구획 검사 통과에는 `Full`을 사용한다.
- 등록 단면 3개와 검증된 기본 외피 구획 23개를 사용한다. 앞단은 첫 Form의 단면에서 국소적으로 막고 배기구 둘레를 열어 둔다. 기존 기수 끝 좌표와 앞단의 편차를 보고서에 남긴다. 캐노피·실제 흡입구·별도 페어링·날개와 실기 판재의 미확정 경계는 이 기본 동체 시험 범위 밖이다.

## C172P 후방 동체

```powershell
python <스킬경로>/scripts/prepare_c172p.py --workspace . --plan <새-계획.json>
& <스킬경로>/scripts/invoke-fusion.ps1 -Plan <계획.json> -Output <새-시험폴더> -Trial Full
& <스킬경로>/scripts/invoke-fusion.ps1 -Plan <계획.json> -Output <새-대조군폴더> -Trial Overcut
python <스킬경로>/scripts/review.py --run <시험폴더>
```

- 원본 AC3D 메시의 등록된 후방 동체(2,012–4,922 mm)를 단면별로 샘플링해 Form 하나의 제어망을 맞춘다. 두 절단 둘레를 열어 두고 상·하부 종방향 경계 두 쌍과 4,372.8 mm의 하판 횡방향 이음을 Fusion에서 분할한다. 원본 메시, 검증된 경계 등록, `projects/C172P/inspection/surface-boundaries/verify-panel-transfer.py`와 A-4F 단면 평가 스크립트의 큐빅 기저가 필요하다.
- `Full`에서 Form 하나, 판재 구획 5개, 인접 관계 7쌍, 열린 둘레 2개, 하판 횡이음 에지 하나가 재열기 후에도 유지돼야 한다. 기준 메시의 독립 표본 797개에 대한 최대 편차는 8 mm 이내로 검사한다. `belly.png`에서 하판 이음이 좌우 측판으로 연장되지 않는지 확인한다.
- `Overcut`은 같은 스테이션의 모든 교차 면을 분할한다. 구획 이름과 인접 목록이 같아도, `local station scope`에서 상판과 측판을 가로지른 에지가 검출되어 `rejected`가 나와야 한다.

## 새 입력 준비

`a4f-panel-plan.json`과 같은 자료 계약을 사용하되 단면과 구획을 다시 정한다. 길이축은 Fusion Y로 등록하고 입력을 mm로 기록한다. 각 단면 구간은 열린 축방향 큐빅 제어망과 닫힌 둘레의 정렬된 제어점을 담는다. 절단 위치에는 길이 스테이션 또는 해당 구간의 중심·경계 곡선 제어점과 목표 면을 찾을 표면 증거점이 필요하다. 승인된 구획의 인접 관계와 경계 각 편의 검증 표본을 준비한다. 허용 외곽 오차와 면적 변화는 입력 정밀도와 목적에 맞게 정한다.

축에 수직인 열린 둘레는 `open_stations_mm`에 입력한다. 앞단을 막는 입력은 `nose_group`과 기수 검증 좌표를 제공한다. 직선으로 등록된 종방향 구획에는 `plane_cuts`와 필요한 목표 면 표본을 쓰고, 면 일부에만 걸치는 횡이음에는 `local_station_cut`에 단면 위치·목표 면 표본·양옆 구획을 입력한다. 이 루프 검사는 축방향 절단 둘레를 대상으로 한다. 표면 안쪽의 개구나 단면 위상이 분기하는 완성 기체는 개구와 피처의 연결에 맞게 제어망 및 검증을 준비한다.
