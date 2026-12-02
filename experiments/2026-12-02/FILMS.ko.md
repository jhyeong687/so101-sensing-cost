# 과제별 영상 원본

[배속 플레이어](https://jhyeong687.github.io/so101-sensing-cost/research/#films)에서 과제·조건·시드를 고를 수 있다. 프로젝트 페이지, 촉각 모니터와 실험 영상은 0.25×, 0.5×, 1×, 1.5×, 2×, 4×를 지원한다.

## 실제 Astra 명령의 재생

[전체 영상 목록](../../docs/media/astra/index.json)에는 종료한 실행을 판정별로 모두 싣는다. 장면을 같은 초기 상태로 되돌린 뒤 저장한 모델의 명령을 순서대로 재실행한다. 물리 시각, 명령 거부, 반환된 말단 좌표, 수신한 촉각 배열과 종료 판정을 원장과 대조한다. 모델 추론 중에는 물리 시계가 정지한다. 판단별 대기시간은 JSON의 `wall_s`에 남는다. 첫 동작 전에 서비스를 잃은 에피소드는 초기 한 프레임과 실제 종료 사유를 저장한다.

각 폴더에 H.264 MP4, 접촉 포스터, 판단 시각과 해시를 담은 JSON, 양쪽 77점 × 3축 힘과 열화상의 NPZ가 있다. 50 fps 영상에 현재 작업 카메라를 표시하고, 고정 4 Hz 열화상에는 해당 열 프레임과 같은 광축·시각의 RGB를 붙인다. 표시한 촉각은 그 비디오 프레임 시각의 샘플이며 NPZ에는 100 Hz 원본이 있다. 소리는 시뮬레이터가 만든 48 kHz 신호다. 이 화면은 연구자가 전체 계측을 확인하는 시야이고, 모델이 실제로 받은 관측은 해당 호출의 입력 원장에 기록된다.

- [단단한 통의 첫 모델 성공 · 원본 영상](../../docs/media/astra/study/warm_transfer/2026130100-A/episode.mp4) · [11개 판단과 종료 판정](../../docs/media/astra/study/warm_transfer/2026130100-A/record.json)
- [새 대기 규칙의 모델 실행](../../docs/media/astra/study/) · [기존 240초 제한에서 중단된 모델 실행](../../docs/media/astra/deadline-pilot/)

## 장치 동작을 설명하는 고정 시연

이 영상들은 각 실험 장치를 어떻게 조작하는지 확인하는 예시다. Astra의 성공 횟수는 호출 원장이 있는 실행에서 집계한다.

| 과제 | 대표 영상 | 확인할 변화 |
|---|---|---|
| 단단한 통 이송 | [전체 경로](../../docs/media/warm/transport.mp4) | 파지, 운반, 트레이에 놓기 |
| 얇은 금속 캔 | [약한 파지와 강한 파지](../../docs/media/materials/grip-comparison.mp4) | 양손의 힘과 하중을 제거한 후 남는 변형 |
| 온도 조건부 시험지 | [34 °C 도달](../../docs/media/lab-tasks/warming.mp4) · [미도달](../../docs/media/lab-tasks/below.mp4) | 온도 판독, 침지·인출 또는 건조 유지 |
| 스포이드 | [정량 분주](../../docs/media/lab-tasks/dropper.mp4) | 버튼 압착과 한 방울의 낙하·도착 |

저장소 루트에서 다음 명령으로 종료 원장을 검사해 빠진 영상을 생성한다. 모델 호출은 발생하지 않는다.

```sh
.venv/bin/python tools/episode_films.py --include-legacy
```

`--watch`를 더하면 등록한 주 실험 96회가 종료될 때까지 새 영상을 저장한다. 시작 시점은 `record.json`의 `start_sim_s`이고 비디오의 0초에 대응한다. 원본 영상과 센서 파일의 SHA-256은 같은 파일의 `media_sha256`에 있다.
