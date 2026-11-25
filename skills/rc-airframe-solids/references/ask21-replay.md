# ASK 21 솔리드 시험 재현

기존 `AircraftModeling_Fusion360` 작업공간의 루트에서 실행한다. `projects/ASK21/rc-input.json`은 기능과 입력 자료를 제공한다. 아래는 ASK 21 선형 스테이션을 사용하는 사례별 어댑터이며 다른 기종에서는 접합 위치와 검증 탐침을 다시 등록한다.

```powershell
$plan = 'projects/ASK21/inspection/rc-example-plan.json'
$result = 'projects/ASK21/inspection/rc-example-result'
python projects/ASK21/prepare_rc_solids.py --input projects/ASK21/rc-input.json --plan $plan
& ./skills/fusion-exterior-form/scripts/invoke-fusion.ps1 -Builder projects/ASK21/build_rc_solids.py -Plan $plan -Output $result -Trial Full
python projects/ASK21/review_rc_solids.py --run $result
```

Python, Fusion 로컬 MCP, ASK 21의 FlightGear 원본과 이전 외형 결과 `projects/ASK21/inspection/full-chord/ask21-exterior.obj`가 필요하다. 이전 외형은 `projects/ASK21/prepare.py --wing-sampling chord --output projects/ASK21/inspection/full-chord`로 생성한다. 재실행에는 새 계획 파일과 출력 경로를 사용한다.

`validation.json`의 `closure_status`와 `assembly_status`를 모두 확인한다. 결과 파일 생성에 성공해도 조립 자체는 실패할 수 있다. `reopened.interface_probes`에서 해치 양쪽 턱과 통로, 주익 소켓과 인접 루트 재료를 확인한다. `negative_controls`는 주익을 의도적으로 동체 안으로 이동시킨 변형 및 해치 턱을 제거한 변형을 잡아야 한다.

이 사례는 1:6 기하 시험이다. 동체·고정 T자 꼬리는 한 솔리드, 좌우 주익과 앞 해치는 탈착 솔리드, 조종면은 닫힌 가동 솔리드로 구성한다. 엘리베이터의 중앙 간섭을 피하기 위해 두 개로 분할한다. 뒤 캐노피는 동체의 외관 면이며 에어브레이크 위치는 주익 외피에 포함된다. 닫힌 몸체를 만드는 단면 로프트는 Form 피팅 여부와 별도로 판정한다. 조이너의 실제 재료, 체결, 벽 두께 및 무게는 이 기하 시험으로 결정하지 않는다.
