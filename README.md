# SO-ARM101 · Sensing Cost

**모든 센서를 매번 전달하는 Astra의 성공률을 유지하면서, 한 작업의 총 API 비용을 얼마나 줄일 수 있을까?**

[프로젝트 페이지 · 센서 기록 재생](https://jhyeong687.github.io/so101-sensing-cost/) · [실험 설계](protocol/STUDY.ko.md) · [장비와 실물 보정](protocol/HARDWARE.ko.md) · [설계 변경 기록과 자산 출처](protocol/DESIGN-LOG.ko.md)

![작업대의 SO-ARM101, 외부 열화상 스탠드와 마이크](docs/media/robot.webp)

## 현재 공개된 것

새 장면, 5축 엔드이펙터 IK, 에이전트용 로컬 관측·동작 인터페이스, 완료 판정기, 실제 CAD에서 렌더한 그리퍼, 센서 시운전 기록을 제공한다. 페이지에서는 동일 시점의 RGB·깊이·촉각·열화상·소리를 함께 재생하고 원본을 받을 수 있다. 공개 기록은 MuJoCo 계측이다. 실물 보정과 GPT-6.2 Astra xhigh의 성공률·과금 비교는 이후 단계다.

| 자료 | 내용 |
|---|---|
| [연구 프로토콜](protocol/STUDY.ko.md) | 같은 지시에서 분기하는 네 장면, 네 전송 방식, 기억·시점 선택 보조 비교, 실패 포함 비용, 성공률 비열등성 |
| [장비 선택과 실물 전환](protocol/HARDWARE.ko.md) | 센서 부품, 설치 좌표·시야, 음향과 열화상의 물리 가정, 실물 교정 절차 |
| [그리퍼](environment/GRIPPER.md) | 사선 턱·센서 창·톱니 랙, 개구 폭, 공개 형상과 정밀 CAD 프로필 |
| [계측 원본](docs/media/trace.json) | 가상 센서 시계열, 시간·단위·표시 범위. [원시 배열](docs/media/bench-raw.npz) · [48 kHz PCM](docs/media/bench.wav) |
| [실물 캡처 도구](environment/CAPTURE.md) | MLX90640 프레임과 명시적으로 선택한 UMIK-1의 PCM, 장치 시각·호스트 시각 저장 |
| [개발 검증 기록](protocol/VALIDATION.ko.md) | 장면·행동·평가·비용 계산·센서 데이터에 대한 통과 조건과 측정 범위 |

## 실행

Python 3.11과 MuJoCo 3.17.0에서 점검했다. 카메라 렌더링에는 OpenGL 컨텍스트가 필요하다. 아래는 저장소 루트에서 실행한다.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/prepare_gripper.py
python environment/bench_capture.py --out runs/commissioning
python environment/pilot_console.py --seed 2026120101 --visibility turned --spacing close
```

마지막 명령은 API 키 없이 로컬 JSONL 인터페이스를 연다. 한 줄씩 명령을 받으며 요청한 이미지의 **로컬 파일 경로**와 실측 상태를 반환한다. API 실험 클라이언트는 이 파일의 실제 픽셀과 교정 정보를 전송해야 한다. 예를 들어 아래 첫 요청은 우측 RGB만 관측한다. 두 번째 요청은 하나의 이동을 실행하고 종료 직후의 손목 RGB와 양쪽 촉각을 반환한다. 아래 좌표는 도구 호출 형식의 예다.

```jsonl
{"op":"observe","sensors":["rgb_right"]}
{"op":"act","xyz_m":[0.19,0.046,0.08],"tilt_deg":-15,"roll_deg":-87.2,"sensors":["wrist_rgb","touch_left","touch_right"]}
```

지원 채널은 `rgb_left`, `rgb_right`, `wrist_rgb`, `depth`, `touch_left`, `touch_right`, `thermal`, `audio`다. 도구의 위치 단위는 m, 기울기·롤은 deg, 턱 간격 `gap_mm`는 mm다. 동작 없이 센서를 다시 읽으면 같은 시각을 돌려준다. `{"op":"finish"}`를 받으면 독립 평가기가 종료 상태를 판정하고 프로세스가 끝난다. `{"op":"give_up"}`도 비용과 실패를 기록할 종료 사유다. 로컬 예제는 명령 이력을 runs/ 아래에 쓴다. 네 비교 조건의 프롬프트·전송량과 전체 API 요청 식별자·청구 내역 연결은 본실험 전에 동결한다.

공개 클론은 준비 명령으로 독립 제작한 개략 그리퍼를 생성한다. 이 연구실 Mac에서는 해시가 일치하는 R4 정밀 CAD를 사용했다. 여섯 STL은 로컬에 보관하고 공개 페이지에 해당 조립 상태의 렌더를 실었다. 두 시각 프로필의 RGB는 다르므로 본실험의 네 조건은 전부 같은 프로필로 구동한다.

로컬 페이지는 `python -m http.server 8000 --directory docs`로 열 수 있다. 장면·조명·메시 재질과 센서 모델의 변경은 Git으로 추적하며, 4.5초 점검 기록을 갱신할 때는 시계열과 렌더를 함께 갱신한다.
