# 제조사 PXSR-GEN3 뷰어 재현

이 디렉터리는 Apple Silicon Mac의 독립된 ARM64 Linux 게스트에서 PaXini PXSR-GEN3 v1.0.7 화면을 여는 도구다. 공식 Windows 설치 패키지의 원본 Electron 앱, 화면, 모델, 직렬 통신 라이브러리를 같은 버전의 Linux ARM64 Electron 20.3.5에서 실행한다. 제조사 앱의 소스는 수정하지 않는다. Apple Silicon의 x86 에뮬레이션 환경에서는 Windows 실행 파일이 Wine의 스택 오류로 첫 화면을 완성하지 못했다. 제조사의 Linux 지원 인증과 실물 센서 검증은 별도다.

## 원본 준비

1. PaXini 중국어 지원 페이지의 자료 검색에서 일련번호를 비운 채 검색한다. Windows용 `GEN3触觉传感器上位机安装包（win）.exe`를 내려받아 `local/vendor-software/PaXini-GEN3-Setup.exe`에 저장한다. 공식 배포물 크기는 148,581,591바이트다. [PaXini 자료 검색](https://paxini.com/cn/developer) · [검증한 Windows 설치 파일](https://cdn-cn.paxini.com//store/pro/unknown/4b99d251-d29f-43d4-9f67-2cf95e6f7fc6.exe)
2. Electron v20.3.5의 `electron-v20.3.5-linux-arm64.zip`을 같은 디렉터리에 저장한다. 이 패키지에는 Chromium 104.0.5112.124가 포함된다. [Electron 공식 배포](https://github.com/electron/electron/releases/tag/v20.3.5) · [공식 체크섬](https://github.com/electron/electron/releases/download/v20.3.5/SHASUMS256.txt)
3. ARM64 Mac에서 OrbStack, Docker CLI, Python 3, unzip, NSIS를 읽는 7-Zip CLI가 필요하다. 아래 명령은 저장소 루트에서 실행한다. `stage.py`는 양쪽 SHA-256을 먼저 확인하고 새 경로에만 앱을 준비한다. `7zz`의 위치가 다르면 `--seven-zip`으로 지정한다.

```sh
python3 tools/vendor-viewer/stage.py \
    local/vendor-software/PaXini-GEN3-Setup.exe \
    local/vendor-software/electron-v20.3.5-linux-arm64.zip \
    local/vendor-software/staged-linux
tools/vendor-viewer/prepare-guest.sh local/vendor-software/staged-linux
```

| 배포물 | SHA-256 |
| --- | --- |
| PaXini Windows NSIS v1.0.7 | `d4dc5df8d0c170ba34d3e2dd00a031a6e554ffeabe4f806104ed2987b6ade774` |
| Electron 20.3.5 Linux ARM64 ZIP | `06f289b28e3f5925a45e0ff565c045b0ae13d96878114171aa4c25cca8bda978` |

준비 스크립트는 새 `so101-pxsr-sandbox` 게스트를 만들고 Debian Bookworm의 Xvfb, Openbox, Mesa, x11vnc, noVNC를 설치한다. 프로그램은 게스트의 일반 사용자로 실행하며 Chromium 기본 샌드박스를 사용한다. 소프트웨어 설치와 setuid helper 설정은 이 게스트 내부에서 수행한다. 호스트와 게스트의 VNC 포트는 루프백에만 바인딩한다. 실물 USB 장치는 전달하지 않는다.

## 실행과 검증

다시 열 때는 `tools/vendor-viewer/start-macos.sh`를 실행한다. 실행기는 운영체제에서 원본 앱의 `pxsr-gen3` 창이 표시되는지 확인한 후 반환한다. [로컬 뷰어 열기](http://127.0.0.1:18767/vnc.html?autoconnect=1&resize=scale&path=websockify)

원본 GUI에서 `HAND → Core → CP-M3025`를 고르고 포트 `/tmp/ttyUSB-PXSR-SIM`을 선택한다. `打开`가 포트 열기다. 재현 화면에는 Core, CP-M3025, HAND, 선택한 가상 포트와 0으로 표시된 Fx·Fy·Fz가 보인다. 화면 저작권은 PaXini에 있다. [제조사 앱 구동 화면](../../docs/media/paxini-application.webp)

가상 보드는 `environment/paxini_virtual_board.py`가 생성한 PTY를 사용한다. 제조사에 포함된 Linux serialport 라이브러리는 PTY를 목록에 표시하지 않아, `sim-bin/udevadm`이 해당 뷰어 프로세스에서만 이 PTY 한 개를 `MuJoCo simulation`으로 등록한다. 원본 GUI 자체가 이 포트에 실제 직렬 요청을 쓴다. `sync_feed.py`는 실험대가 선택한 MuJoCo 프레임을 게스트에 보내고 게스트가 기록한 요청 수, 스트리밍 여부, 마지막 요청을 `local/vendor-software/viewer-status/virtual-board.json`에 돌려준다.

원본 HAND 앱은 시뮬레이터의 16바이트 식별자 `MUJOCO-SIM02.12`를 읽고, 점 수와 연결 슬롯을 조회한 뒤 스트리밍을 시작한다. 마지막 다섯 자리는 제조사 HAND 인터페이스 호환 버전이다. 가상 포트에 실제 펌웨어를 기록하지 않는다. PTY에 이전 프레임이 남아 있으면 비워질 때까지 추가 전송을 보류한다. 원본 앱에서 왼쪽 합력 3축을 읽고, SDK 보드 예제로 복호화한 값과 대조해 공개 시연을 만들었다. [제조사 HAND 버전 목록](https://paixni-update.oss-cn-shenzhen.aliyuncs.com/pxsr-gen3/release/board/update.json) · [깊은 파지 원본 앱 기록](../../docs/media/grasp/pxsr/index.json)

```sh
curl -fsS -o /dev/null http://127.0.0.1:18767/vnc.html
cat local/vendor-software/viewer-status/virtual-board.json
```

현재 확인한 사용자 메뉴는 포트 열기, 데이터 기록 시작·중지, 출력 폴더 열기, 교정, 펌웨어 업데이트다. v1.0.7 화면·사용설명서에서 센서 CSV 재생을 확인하지 못했다. 원본 Windows 설치 파일, 압축 해제한 제조사 앱과 모델, Electron 배포 파일, 게스트 파일시스템은 공개 저장소에서 제외한다.
