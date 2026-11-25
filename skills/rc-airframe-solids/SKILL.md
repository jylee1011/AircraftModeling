---
name: rc-airframe-solids
description: Turn a registered aircraft exterior into fabrication-oriented RC aircraft components. Use to decide which visible panels become independent solids, assign small transitions and mating faces, and verify closure, assembly access, and control movement in Fusion 360. RC 항공기 외피의 제작 분할, 접합, 조립 및 솔리드 검증에 사용한다.
---

# RC 외피 제작 분할과 솔리드

1. 닫힌 상태의 기준 외형을 보존한다. 외형을 확인한 자료와 실제 연결 구조 자료를 구별한다. 축척, 제작법, 운반 크기, 가동 범위, 배터리와 고정부 접근을 확인한다. 아직 정하지 않은 값은 기하 시험의 가정으로 기록한다.
2. 보이는 이음마다 판단한다. 실제 상대 운동이나 정비·운반을 위한 분리가 필요하면 독립 부품으로 만든다. 재료·제작 공정 때문에 나눠야 하는 경우 생산용 분할로 기록한다. 외관만 재현할 때는 같은 부품의 면 경계로 남긴다. 실기의 분리 여부는 근거이며 RC 제작 판단은 이 요구에 따른다.
3. 좁은 단차·전이 띠·숨은 끝면에는 소유 부품을 지정한다. 샘플 단면, 원본 객체, 필요시 교차 검사를 사용해 누락, 의도된 간극, 관통을 구별한다. 열린 에지 개수나 실루엣만으로 판정하지 않는다. 고정측과 분리측 모두의 내부 끝면과 공동을 설계한다.
4. [접합 검사](references/joint-validation.md)에서 해당 정책을 선택해 구현한다. 같은 부품의 교차부는 공통 트림과 봉합, 탈착부는 안착면·턱·위치결정과 조립 여유, 가동부는 개별 폐쇄와 운동 공간을 적용한다. 주익 외피의 단차와 구조 조이너의 하중 경로를 따로 다룬다. 동일한 기체에서 여러 정책을 사용할 수 있다.
5. 기체별 계획 입력에 구획, 소유, 연결 정책, 자료, 불확실성을 기록한다. 각 제작 부품이 닫힌 네이티브 솔리드인지 저장 후 재열기로 검증한다. 부품 사이 간극은 별도로 검사하고 중립·삽입·조종 위치에서 검증 범위를 기록한다. 외형 비교와 단면 이미지, CAD 파일, 합격·실패 수치를 함께 제공한다.

시각 외피 준비는 `aircraft-exterior-reconstruction`, 편집 가능한 Form 피팅과 저장 검사는 `fusion-exterior-form`을 사용한다. Form에서 만든 표면, 솔리드 로프트, 얇은 셸 등 부위별로 필요한 모델링 기능을 선택하고 실제 사용한 표현을 보고한다.

검증 사례를 다시 실행할 때는 [ASK 21 재현](references/ask21-replay.md)을 사용한다.
