---
name: fusion-exterior-form
description: Reconstruct registered aircraft display exteriors in Autodesk Fusion 360 as editable T-Spline Forms, transfer evidence-backed panel boundaries to native faces, and verify the reopened F3D. Use when an exterior panel mesh, registered sections, or a validated control cage must become a Fusion Form and a visual review. Fusion 360 외피 Form 생성·판재 경계 이전·저장 후 검증에 사용한다.
---

# Fusion 360 외피 Form

1. 외피가 어떤 기체·자세·범위를 나타내는지 확인한다. [자료 구성 판정과 보완](../aircraft-exterior-reconstruction/references/reconstruction-readiness.md) 후 필수 범위가 준비되었을 때 Form 생성을 시작한다. 진행이 막히면 보완 결과와 영향을 받는 범위를 보고하고 사용자 결정을 받는다. 입력의 좌표축과 단위, 경계의 시작·끝·인접 구획, 남겨야 할 개구를 기록한다. [근거 일관성](../aircraft-exterior-reconstruction/references/reference-consistency.md)에 따라 추정 입력을 교차 확인하고, 새 자료가 들어오면 이전 단면·전이·접합을 대조한다.
2. 단면 순서와 둘레가 등록된 관형 외피에는 그 제어망으로 적은 수의 연속 Form을 만든다. [횡단면 근거](../aircraft-exterior-reconstruction/references/section-evidence.md)에 따라 투영 폭, 횡단면, 표면점과 제어점을 구별한다. 날개 뿌리나 개구처럼 형상과 폭의 소유가 바뀌는 곳은 해당 부위의 단면과 전이를 준비한다. 외곽 오차나 접합 오류가 크면 단면 대응·제어망·접합을 먼저 수정한다. 캐노피·카울·페어링·가동면은 실제 경계와 간극에 맞춰 처리한다.
3. Form이 생성한 연속 BRep을 기준으로 등록된 경계를 적용한다. `Split Face`를 사용해 표면의 기하를 보전하고, 같은 구획에 속하는 보조 분할면에는 공통 구획 ID를 준다. 판재 구획마다 Form을 하나씩 만들어 외곽을 다시 맞추는 방식은 경계 연속성이 별도로 검증될 때 사용한다. BRep의 주기 이음은 같은 면이 한 에지를 두 번 쓸 수 있으므로, 열린 에지는 `BRepEdge.coEdges`의 실제 사용 횟수로 센다.
4. 작업은 새 문서에서 진행한다. 저장한 `.f3d`를 새 문서로 다시 열어 편집 가능한 Form/T-Spline, 열린 둘레, 양쪽 구획의 인접 관계, 면별 구획 ID를 재검사한다. 대표 단면이나 등록한 표면 표본의 변위를 측정하고 분할 전후의 면적·개구를 대조한다. 접합 틈이나 목표 구획 밖으로 연장한 이음처럼 입력에서 확인하려는 오류를 대조군으로 시험한다. 수정 후 성공 판정을 새 출력 폴더에서 재실행한다.
5. 재열기한 모델에서 구획이 보이는 사선과 관련 정투영을 생성해 확인한다. 전기체처럼 좌우와 높이를 함께 맞춰야 할 때는 정면 높이별 폭과 같은 위치의 단면 편차를 측정하고 형상 판정을 F3D 닫힘·접합 검사와 함께 보고한다. 임시 절단용 면과 같은 구획 안의 보조 에지를 실기 판재 경계로 표시하지 않는다. 테스트한 입력·자세·범위와 새 기체에서 준비가 필요한 조건을 보고한다.

## 실행 절차

A-4F 기본 동체와 C172P 후방 외피의 벤치마크, 새 입력에 필요한 자료는 [Fusion 재현 절차](references/native-replay.md)를 따른다. 해당 기종의 계획 생성기([A-4F](scripts/prepare_a4f.py), [C172P](scripts/prepare_c172p.py))를 고르고 [로컬 Fusion 호출기](scripts/invoke-fusion.ps1), [Fusion 빌더](scripts/fusion_form.py), [검토 화면 생성기](scripts/review.py)를 공통으로 사용한다.
