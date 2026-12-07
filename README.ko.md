# Windows Computer MCP

Windows 앱과 전용 Chromium을 MCP로 조작하는 서버입니다. 로컬 웹 콘솔에서 닉네임 신청 승인, 접속 허용 범위, 독점 사용권과 원격 사용 스위치를 관리합니다.

**0.4.5 Preview · Windows Server 2022 Desktop Experience / Windows 11 x64**

[English](README.md) · [운영 안내](docs/operations.md) · [소스 빌드](docs/build.md) · [AI 사용 가이드](docs/agent-control-guide.md)

## 재부팅 후 ON/OFF 복원

웹 콘솔과 트레이에서 선택한 원격 사용 ON/OFF를 저장하여 서버 재시작·Windows 재부팅 후 복원합니다. 신청 접수 열기/닫기도 저장합니다. 새 설치는 원격 사용 OFF로 시작하며, 선택을 한 번 바꾸면 이후 시작에 적용됩니다. 0.4.4에서 처음 업데이트한 뒤에도 첫 실행은 OFF이며 기존 등록·인증 정보는 유지합니다.

서버 중지는 저장된 ON 선택을 OFF로 덮어쓰지 않습니다. 다음 시작을 차단하려면 **원격 사용 OFF**를 먼저 선택하세요. 재부팅 전 사용 중이던 AI의 제어권과 MCP 세션은 복원하지 않습니다. 다시 연결하고 `control_acquire`로 사용권을 얻어야 합니다.

이 설정은 서버 프로세스가 실행된 뒤의 접속 상태입니다. Windows 화면 제어에는 선택한 계정의 로그인된 잠금 해제 데스크톱이 필요합니다. 로그온 예약 작업은 부팅만으로 로그인 화면을 우회하지 않습니다.

## 설치

이번 공개본은 소스입니다. 기존 **0.4.4 EXE에는 0.4.5의 ON/OFF 복원 기능이 없습니다.** [소스 빌드](docs/build.md)로 검증된 ZIP 또는 설치기를 만드세요. GitHub 소스 다운로드 ZIP은 배포 manifest가 없는 체크아웃이므로 먼저 `scripts/package.py build`를 실행합니다.

검증된 패키지를 푼 폴더에서 실제 IP로 바꿔 실행합니다. 같은 설치 소유자 계정의 관리자 PowerShell을 사용하세요.

```powershell
.\scripts\install.ps1 -InstallDir 'C:\MCP\WindowsComputer' `
  -BindAddress '192.168.50.10' -AllowedClientIp '192.168.50.20' `
  -Managed -ServerName 'Windows test server'
.\scripts\configure-host.ps1 -InstallDir 'C:\MCP\WindowsComputer'
.\scripts\register-startup.ps1 -InstallDir 'C:\MCP\WindowsComputer'
```

일반 권한의 선택한 Windows 계정에서 `C:\MCP\WindowsComputer\launch.ps1`을 실행합니다. 소스로 트레이/웹 관리자를 실행하는 방법은 [운영 안내](docs/operations.md)를 보세요.

새 Managed 설치의 신청 허용 범위 기본값은 `0.0.0.0/0`(모든 IPv4)입니다. 로컬 콘솔에서 원하는 범위로 설정하고 클라이언트를 승인합니다. 범위 변경은 저장 즉시 적용되며 수신 주소·포트 변경은 재시작이 필요합니다. 기존 설치 업데이트는 기존 설정과 인증 정보를 유지합니다.

## AI 등록

HTTPS 서버는 별도 브리지 없이 직접 등록합니다. 예시 호스트를 콘솔의 실제 주소로 바꾸세요.

```powershell
claude mcp add --transport http --scope user windows-computer https://windows-mcp.example-tailnet.ts.net:8765/mcp
```

Claude에서 `/mcp` → 서버 → 인증을 선택하고 브라우저에서 새로운 닉네임으로 신청한 뒤 서버 콘솔에서 승인합니다.

Codex 클라이언트의 `%USERPROFILE%\.codex\config.toml` 맨 위, 첫 `[섹션]`보다 앞에 다음을 넣습니다. `CODEX_HOME`을 지정했다면 해당 폴더를 사용합니다. 같은 키가 있으면 교체하고 중복 추가하지 않습니다.

```toml
mcp_oauth_credentials_store = "file"
```

```powershell
codex mcp add windows-computer --url https://windows-mcp.example-tailnet.ts.net:8765/mcp
codex mcp login windows-computer
```

HTTP 전용 서버의 로컬 연결 프로그램은 [운영 안내](docs/operations.md)를 참고하세요. 브리지 EXE와 `_internal`을 포함한 전체 폴더가 필요하며, 명령의 경로만 등록해도 프로그램이 설치되는 것은 아닙니다.

## 기능과 제한

- Windows 창·UIA 탐색, 화면 캡처, 키보드·마우스 입력
- Playwright 탭·탐색·DOM·입력·캡처
- 웹/트레이 콘솔, OAuth 승인, IP/CIDR 제한, 독점 사용권과 관리자 강제 회수
- 설정 가능한 미사용 사용권 해제
- 별도 Windows PC에서 1920×1080 RDP 세션을 연결·유지하는 선택 기능

RDP는 사용 가능한 Windows 데스크톱을 제공하는 한 방법입니다. 콘솔 데스크톱이 유지되면 반드시 필요하지는 않습니다. 로그인 화면·잠금·UAC 우회 기능은 없습니다. 임의 셸·레지스트리 변경·파일 교체를 MCP 도구로 제공하지 않습니다.

## 개발과 라이선스

Python 3.12.14와 고정된 `uv.lock`을 사용합니다. `uv sync --frozen`, `uv run playwright install chromium`, `uv run pytest -q -rs`로 개발 환경을 확인합니다. 실제 데스크톱·관리자 설치 수명주기 검사는 별도 실행 조건이 있습니다.

프로젝트 코드는 MIT 라이선스입니다. 의존성은 각자의 라이선스를 따릅니다. 빌드 결과 재배포 시 `scripts/collect-notices.py`로 고지를 포함하세요.
