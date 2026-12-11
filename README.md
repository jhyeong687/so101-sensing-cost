# Sensor Skillbook

*When a Robot Needs to Sense — Input Cost, Timing, and Encoding* · SO-ARM101 / MuJoCo

**로봇이 조작할 때, 어떤 센서 데이터를 언제 받아야 할까?**

Sensor Skillbook은 이동·그리퍼 제어와 센서 데이터 요청을 연결하는 실험 인터페이스다. MuJoCo에서 같은 모델과 조작 명령을 두고 데이터가 돌아오는 세 가지 방식을 비교했다. 일곱 센서를 자동으로 전달하거나(A), 필요한 채널의 데이터를 별도 요청으로 받거나(C), 이동 명령과 함께 요청해 동작 직후 데이터를 받는다(E).

[통합 프로젝트 페이지](https://jhyeong687.github.io/so101-sensing-cost/) · [최신 논문 PDF](https://jhyeong687.github.io/so101-sensing-cost/sensing-feedback/When-a-Robot-Needs-to-Sense.pdf) · [호출별 로봇 실행 데모](https://jhyeong687.github.io/so101-sensing-cost/#astra-runs) · [센서 실험실](https://jhyeong687.github.io/so101-sensing-cost/#field-study) · [데이터와 재현 코드](https://jhyeong687.github.io/so101-sensing-cost/#record)

**공동 제1저자**　Jinhyeong Lee · Dowon Kim · Sia Park · Seunghyeon Park · Donggeun Choi (동등 기여)

## 16개 장면의 본실험

네 과제의 같은 16개 장면을 세 관측 방식으로 실행했다. 세 조건은 각각 15/16회 성공했다. 전체 센서 전달, 별도 요청, 동작에 묶은 요청에서 모델 판단 횟수는 각각 134회, 270회, 192회였다. 실패한 실행까지 포함한 성공 한 건당 API 단가 환산액은 각각 $0.638, $0.930, $0.876이었다. [실험 설계와 기록](experiments/2026-12-05/README.ko.md) · [48회 실행 원장](experiments/2026-12-05/subscription-study/episodes.csv)

## 네 장면 파일럿

네 과제에서 같은 장면을 전체 센서와 선택 관측으로 한 번씩 실행했다. 두 조건 모두 4/4회 성공했다. 선택 관측에서 한 판단의 평균 환산비는 20.6% 낮았고, 종료까지의 호출은 41회에서 71회로 늘었다. 네 작업의 합산 비용은 $3.6604에서 $5.0299로 37.4% 올랐다. 구독 세션의 토큰 사용량을 공개 API 단가로 환산한 값이다. 과제당 한 장면이므로 성공률 유지 여부와 다른 장면에서의 비용 차이는 후속 실험에서 검증한다.

[초기 파일럿 PDF](https://jhyeong687.github.io/so101-sensing-cost/research/manuscript.pdf) · [그림과 한국어 결과 해설](https://jhyeong687.github.io/so101-sensing-cost/research/#results) · [8회 실행 영상과 대기 시간](https://jhyeong687.github.io/so101-sensing-cost/research/#films) · [심투리얼 계획](https://jhyeong687.github.io/so101-sensing-cost/research/#sim-to-real) · [논문과 그림 소스](paper/README.md)

초기 파일럿에서 과제 버튼을 누르면 해당 실행의 1080p·50 fps 작업 카메라가 재생된다. 영상 옆에는 Astra가 그 호출에서 받은 센서 표본과 촬영 시각, 로봇 상태, 선택한 명령, 실행 결과가 바뀐다. [얇은 캔의 16번째 판단](https://jhyeong687.github.io/so101-sensing-cost/?task=can_transfer&condition=C&call=16#top)에는 7.85초 왼쪽 RGB와 5.75초 열화상이 들어갔다. 연구자용 접촉 지도와 전체 마이크 기록도 같은 시뮬레이션 시각에서 확인할 수 있다. 8편의 고해상도 작업 카메라는 보관한 명령을 다시 실행해 만들었다. [영상 생성 코드](tools/render_study_camera.py) · [프롬프트·첨부 검증 코드](tools/publish_call_inputs.py)

![작업대의 SO-ARM101, 외부 열화상 스탠드와 마이크](docs/media/robot.webp)

## 현재 공개된 것

새 장면, 5축 엔드이펙터 IK, 이동·그리퍼 명령과 센서 데이터 요청을 받는 인터페이스, 완료 판정기, 실제 CAD에서 렌더한 그리퍼, 센서 시운전 기록을 제공한다. 페이지에서는 동일 시점의 RGB·깊이·촉각·열화상·소리를 함께 재생하고 원본을 받을 수 있다. 공개 기록은 MuJoCo 계측이다. 네 과제에서 실제 GPT-6.2 Astra xhigh의 판단을 실행하며, 입력·응답·물리 판정과 구독 영수증의 API 단가 환산을 기록한다. [과제별 실험 원자료와 재현](experiments/2026-12-02/README.md)

| 자료 | 내용 |
|---|---|
| [연구 프로토콜](protocol/STUDY.ko.md) | 같은 지시에서 분기하는 네 장면, 네 전송 방식, 기억·시점 선택 보조 비교, 실패 포함 비용, 성공률 비열등성 |
| [어떤 센서를 언제, 얼마나 자세히 볼 것인가](protocol/EXPERIMENT-PLAN.ko.md) | 가열 순간을 고르는 시험지 과제, 촉각 시점 선택, 관측 상세도와 기억 비교, 표본·비용 판정. [34 °C 관측 그래프](https://jhyeong687.github.io/so101-sensing-cost/research/#timed-sensing) |
| [온도로 분기하는 시험지와 스포이드](protocol/LAB-TASKS.ko.md) | 같은 지시의 온도 도달·미도달, 접촉과 결과 확인, MuJoCo 예시 실행 |
| [장비 선택과 실물 전환](protocol/HARDWARE.ko.md) | 센서 부품, 설치 좌표·시야, 음향과 열화상의 물리 가정, 실물 교정 절차 |
| [PaXini GEN3 실물 자료 대조](protocol/PAXINI.ko.md) | 고속보드 자동 푸시, 77점 축 부호와 단위, 제조사 프로그램과 Windows 시연 |
| [그리퍼](environment/GRIPPER.md) | 사선 턱·센서 창·톱니 랙, 개구 폭, 공개 형상과 정밀 CAD 프로필 |
| [계측 원본](docs/media/trace.json) | 가상 센서 시계열, 시간·단위·표시 범위. [원시 배열](docs/media/bench-raw.npz) · [48 kHz PCM](docs/media/bench.wav) |
| [실물 캡처 도구](environment/CAPTURE.md) | MLX90640 프레임과 명시적으로 선택한 UMIK-1의 PCM, 장치 시각·호스트 시각 저장 |
| [개발 검증 기록](protocol/VALIDATION.ko.md) | 장면·행동·평가·비용 계산·센서 데이터에 대한 통과 조건과 측정 범위 |

## MuJoCo와 PaXini를 한 창에서 보기

[작업별 센서 계측](https://jhyeong687.github.io/so101-sensing-cost/#materials)에서 캔 파지, 바이알, 시험지 두 조건, 스포이드 분주, 따뜻한 통 이송을 고른다. 50 fps 카메라, 100 Hz 손끝 힘, 4 Hz 열영상, 48 kHz 합성 소리를 같은 시각에 조회한다. 강한 그립에서 캔 벽에 남은 변형과 국소 발열 추정치를 보여준다. 연구자는 모든 채널을 보고 에이전트는 선택한 스킬의 결과를 받는다. 같은 스킬북에서 `--sample can` 또는 `--sample vial`로 시료를 바꾼다. [시료 구조·물리 가정·시운전 결과](protocol/MATERIALS.ko.md)

[그리퍼 촉각 모니터](https://jhyeong687.github.io/so101-sensing-cost/bench.html)에서 카메라를 바꾸거나 양쪽 패드의 힘 벡터와 MuJoCo 접촉점을 대조할 수 있다. 시연은 50 fps 카메라와 100 Hz 촉각을 같은 시계로 재생한다. 로컬에서는 **Open Workbench.command**로 같은 뷰어를 열고 `--monitor`로 실험 중 점별 힘을 기록한다. 제조사 소프트웨어는 심투리얼 대조용으로 보관했다. [실험 창과 재현 절차](protocol/WORKBENCH.ko.md) · [공간·힘·시각 검증](docs/media/monitor/audit.json) · [따뜻한 통 이송 점검 영상](docs/media/warm/transport.mp4)

프로젝트 첫 화면에서 **34 °C 조건부 시험지**, **스포이드로 종이에 한 방울 놓기**, **15초 금속 캔 파지**를 고른다. 온도 조건에는 같은 지시를 준 도달·미도달 기록이 있다. 전체 동기화 기록에서는 캔 파지의 카메라·양손 촉각·열·소리를 함께 본다. [작업 시연](https://jhyeong687.github.io/so101-sensing-cost/#demos) · [전체 동기화 기록](https://jhyeong687.github.io/so101-sensing-cost/#all-sensors)

## 실행

Python 3.11과 MuJoCo 3.17.0에서 점검했다. 카메라 렌더링에는 OpenGL 컨텍스트가 필요하다. 아래는 저장소 루트에서 실행한다.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/prepare_gripper.py
python environment/bench_capture.py --out runs/commissioning
python environment/skillbook.py --condition C --seed 2026120101 --visibility thermal_only --spacing close
```

마지막 명령은 **스킬북**을 연다. 입력은 한 줄에 JSON 하나다. Astra 또는 사람이 목표와 명령 목록을 받고, 한 턴에 조작 명령이나 센서 데이터 요청을 보낸다. `sense_heat`는 가상 MLX90640의 열영상을 읽고, `feel_contact`는 두 패드의 77점 힘을 한 쌍으로 읽는다. `move`와 `set_grip`은 실행 상태를 반환한다. 선택형 조건에서는 별도 관측 스킬을 골라야 다음 센서 결과가 온다. 같은 장면에서 받은 첫 관측에 따라 다음 선택이 달라진다.

```jsonl
{"skill":"sense_heat"}
{"skill":"feel_contact"}
```

스킬은 `look_left`, `look_right`, `look_wrist`, `measure_depth`, `sense_heat`, `feel_contact`, `listen`, `move`, `set_grip`, `finish`, `give_up`이다. 위치는 m, 기울기·롤은 deg, 간격은 mm다. 이동 요청 예시는 `{"skill":"move","xyz_m":[0.19,0.046,0.08],"tilt_deg":-15}`다. 완료 선언 시 시뮬레이터가 독립적으로 판정하고 세션을 닫는다.

`--condition A`는 매 비종료 판단에 가용 센서 전체를, B는 처음 `select_kit`에서 지정한 조합을 반환한다. C는 선택한 감각만, D는 같은 인터페이스에 Astra가 보존할 `valid_facts` 목록을 추가한다. `runs/` 아래에 받은 입력과 결과를 줄 단위로 보관한다. 이 기본 세팅은 로컬 실행기가 요청한 이미지 파일 경로와 수치를 반환하는 단계다. 유료 API를 연결할 때는 해당 픽셀·교정 정보·약정한 과거 맥락을 전송하고 모델 배포 ID와 실제 사용량을 별도 기록한다. [스킬북 구현](environment/skillbook.py) · [단일 동작과 복합 호출을 점검하는 저수준 콘솔](environment/pilot_console.py)

공개 클론은 준비 명령으로 독립 제작한 개략 그리퍼를 생성한다. 이 연구실 Mac에서는 해시가 일치하는 R4 정밀 CAD를 사용했다. 여섯 STL은 로컬에 보관하고 공개 페이지에 해당 조립 상태의 렌더를 실었다. 두 시각 프로필의 RGB는 다르므로 본실험의 네 조건은 전부 같은 프로필로 구동한다.

로컬 페이지는 `python -m http.server 8000 --directory docs`로 열 수 있다. 장면·조명·메시 재질과 센서 모델의 변경은 Git으로 추적하며, 4.5초 점검 기록을 갱신할 때는 시계열과 렌더를 함께 갱신한다.
