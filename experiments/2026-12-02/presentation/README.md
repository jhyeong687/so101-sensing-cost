# Sensor Skillbook 발표용 비교 실험

네 과제에서 최초 배정한 장면 한 개를 전체 센서(A)와 단계별 선택(C)으로 한 번씩 실행한다. 각 실행은 같은 지시와 초기 상태에서 독립적으로 시작한다. 전체 등록 계획에서 첫 장면만 발표 범위로 정한 시각은 범위 기록에 남겼다.

[에피소드별 비교 CSV](comparison.csv) · [모델이 실제로 요청하고 받은 센서](sensor-use.csv)

| 과제 | 조건 | 물리 판정 | 모델 호출 | 입력 / 출력 토큰 | 환산 USD | 실제 경과 | 영상 |
|---|---|---|---:|---:|---:|---:|---|
| 단단한 통 | A | 성공 | 11 | 133,682 / 2,532 | 0.9149 | 38분 57초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/warm_transfer/2026130100-A#films) |
| 단단한 통 | C | 성공 | 19 | 190,146 / 2,548 | 1.2700 | 60분 33초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/warm_transfer/2026130100-C#films) |
| 순간 가열 시험지 | A | 성공 | 10 | 123,232 / 3,874 | 1.1408 | 70분 5초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/thermal_window/2026130200-A#films) |
| 순간 가열 시험지 | C | 성공 | 16 | 164,095 / 5,916 | 1.3646 | 56분 31초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/thermal_window/2026130200-C#films) |
| 스포이드 | A | 성공 | 7 | 83,380 / 933 | 0.5030 | 45분 27초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/dropper/2026130300-A#films) |
| 스포이드 | C | 성공 | 15 | 153,197 / 2,201 | 1.0694 | 50분 38초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/dropper/2026130300-C#films) |
| 얇은 캔 | A | 성공 | 13 | 159,128 / 3,062 | 1.1017 | 33분 32초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/can_transfer/2026130400-A#films) |
| 얇은 캔 | C | 성공 | 21 | 211,117 / 3,961 | 1.3260 | 99분 53초 | [재생](https://jhyeong687.github.io/so101-sensing-cost/research/?film=study/can_transfer/2026130400-C#films) |

검증된 종료 기록 8 / 8회. 과제당 장면이 하나이므로 성공률 보존과 비용 절감률의 일반화는 후속 실험에서 검증한다.

A는 매 판단에 RGB 3대, 손목 깊이, 열화상, 소리, 왼손·오른손 촉각을 받는다. C는 동일한 스킬북에서 필요할 때 관측을 요청한다. 모델은 두 조건 모두 다음 스킬과 종료를 직접 결정한다. 같은 이력 보존 규칙을 적용했다.

처음에는 두 과제를 병렬 실행했다. 19시 57분부터 최대 네 개의 서로 다른 과제를 동시에 실행했다. 같은 과제의 A·C 순서는 유지했다. 서비스 대기와 캐시 사용량은 실행 시간대와 병렬도에 따라 달라질 수 있다.

통계의 단위는 한 에피소드다. 재관측, IK 오류, 잘못된 명령도 합산했다. 입력에는 캐시 읽기, 출력에는 추론 토큰이 포함된다. 구독이 반환한 사용량에 등록한 Standard API 단가를 적용했다. 실제 API 청구액은 수집하지 않았다. 실제 경과는 첫 요청 제출부터 마지막 로컬 처리까지이며, 모델 대기의 합과 물리 시뮬레이션 시간도 CSV에 따로 담았다.

센서별 CSV에는 해당 감각 스킬을 직접 요청한 횟수, 최신 관측 칸에 그 센서를 실은 호출 수, 그 안에서 서로 다른 측정 시각 수, 과거 관측 원본을 재전송한 호출 수를 담았다. feel_contact 한 번으로 양손을 읽으므로 왼손·오른손의 요청 횟수는 중복 합산하지 않는다.

공개 페이지의 영상 선택기에서 동작 영상과 실제 대기를 포함한 경과 영상을 전환하고 배속을 바꿀 수 있다. 오프라인 묶음의 index.html에서도 동일한 두 시간축을 제공한다. 각 과제의 evidence.zip에는 입력 JSON, 원본 첨부, 행동, 처리 결과 및 모델 응답 사용량이 있다. forces.json과 sensors.npz는 해당 행동을 MuJoCo에서 독립 재현한 동기화 표본이다. 순간 가열 과제에서는 12초 이내 처음 34 °C에 도달한 뒤 침지하면 된다. 침지 시점의 온도는 개별 종료 재현 기록에 따로 있다.

[연구 페이지](https://jhyeong687.github.io/so101-sensing-cost/research/#results) · [범위 변경 시점](../data/presentation-scope.json) · [실험 원자료](../data/agents/)
