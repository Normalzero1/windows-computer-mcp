# 운영 안내

## 서버 관리

GUI 설치기 또는 소스로 빌드한 `WindowsComputerManager.exe`의 서버 설정을 실행하면 Windows 작업 표시줄 우측 트레이 아이콘과 루프백 웹 콘솔이 실행됩니다. 관리자 웹은 `127.0.0.1`에서만 제공되며 트레이가 발급한 일회용 열기 링크로 접근합니다.

PowerShell 소스 설치 후에도 트레이/웹 관리자를 직접 실행할 수 있습니다. 설치 시 선택한 Windows 계정의 일반 권한 세션에서 실행하세요. 관리자 권한으로 실행 중인 별도 서버가 있으면 먼저 정상 종료합니다.

```powershell
$root = 'C:\MCP\WindowsComputer'
$current = (Get-Content -Raw -LiteralPath "$root\current.json" | ConvertFrom-Json).release
& "$root\releases\$current\.venv\Scripts\python.exe" -m windows_computer_mcp manager --config "$root\shared\config\server.json"
```

GUI 설치는 작업/바로가기를 구성합니다. PowerShell의 `register-startup.ps1`은 설치 소유자/선택 실행 계정의 로그온에 연결하며 Windows 부팅만으로 로그인을 생성하지 않습니다.

## 원격 사용과 신청 접수

원격 사용 ON은 승인된 연결이 제어권을 얻을 수 있다는 뜻입니다. OFF를 선택하면 제어권도 회수합니다. 한 번에 하나의 MCP 세션만 화면을 관측·조작할 수 있습니다. 같은 PC·동일한 인증 정보를 사용하는 다른 MCP 세션도 별도 사용자로 취급하여 동시에 제어하지 못합니다.

0.4.5부터 원격 사용 ON/OFF와 신청 접수 열기/닫기는 `shared/data/access.sqlite3`의 `operator_switches`에 즉시 저장됩니다. 정상 종료·프로세스 재시작·재부팅 이후 복원됩니다. 종료를 위한 임시 차단은 저장값을 바꾸지 않습니다. 다음 시작을 OFF로 하려면 종료 전에 원격 사용 OFF를 선택하세요.

새 설치와 이전 버전에서 첫 업데이트한 서버는 저장된 선택이 없으므로 원격 사용 OFF로 시작합니다. 제어권·진행 중 작업·MCP 세션은 저장하지 않습니다. 신청 접수 열기가 저장되어도 허용 범위가 비어 있으면 접수를 닫습니다. 이후 범위를 저장하면 적용됩니다.

## 네트워크와 인증

수신할 실제 IPv4를 선택합니다. LAN HTTP 또는 Tailscale IPv4에 바인딩한 HTTPS를 사용할 수 있습니다. HTTPS 인증서는 해당 서버의 Tailscale 호스트 이름에 발급됩니다. Tailscale Serve 같은 역방향 프록시를 앞에 두는 구성은 지원하지 않습니다. 서버는 프록시 헤더를 신뢰하지 않고 소켓의 실제 peer IP를 검사합니다.

Managed 새 설치의 접수 허용 범위 기본값 `0.0.0.0/0`은 모든 IPv4입니다. 콘솔에서 원하는 IP/CIDR로 바꾸면 저장 즉시 기존 요청에도 적용합니다. 범위에서 제외된 연결은 접근이 거부되고 제어권이 회수됩니다. 수신 주소·포트 변경에는 재시작이 필요합니다. 네트워크 경로, Tailscale 정책 및 다른 Windows 방화벽 규칙은 별도로 적용됩니다.

OAuth 등록은 브라우저에서 사용하지 않은 닉네임을 제출하고 서버 콘솔에서 승인합니다. 승인된 닉네임은 폐기 후에도 재사용하지 않습니다. OAuth 자격 증명을 잃어버린 클라이언트는 새 닉네임으로 등록합니다. 클라이언트 인증과 화면 독점 사용권은 별도입니다.

## HTTPS 직접 연결

README의 `claude mcp add --transport http` 또는 Codex URL 등록을 사용하세요. Claude는 `/mcp`에서 인증합니다. Codex에는 파일 저장 설정을 권장하며 `.credentials.json`은 비밀 파일이므로 공유하지 않습니다. 기존 Bearer 헤더 등록에서 OAuth로 전환할 때는 기존 등록을 먼저 정리합니다.

## HTTP 호환 브리지

빌드한 클라이언트 폴더를 **통째로** 클라이언트 PC에 복사합니다. 아래는 `C:\MCP\Client`에 EXE와 `_internal`이 실제로 있는 경우의 예시입니다.

```powershell
Test-Path -LiteralPath 'C:\MCP\Client\WindowsComputerBridge.exe'
& 'C:\MCP\Client\WindowsComputerBridge.exe' --help
claude mcp add --transport stdio --scope user windows-computer -- 'C:\MCP\Client\WindowsComputerBridge.exe' --url http://192.168.50.10:8765/mcp
```

NSIS 설치기를 사용했다면 실제 EXE 위치는 `<설치 폴더>\tools\0.4.5\WindowsComputerBridge.exe`입니다. 위 예시 경로 대신 그 경로를 등록하세요. Claude에게 `connection_start`를 요청하면 브라우저 신청 화면이 열립니다. 승인 후 `connection_status`와 도구 목록을 확인합니다. 이 방식은 Windows 자격 증명 관리자에 OAuth 정보를 저장합니다.

## Windows 화면과 RDP

선택 계정의 로그인된 잠금 해제 데스크톱이 있어야 Windows 입력이 가능합니다. RDP 연결 해제·화면 잠금·로그오프 뒤에는 화면 제어가 불가능할 수 있습니다. UAC 보안 데스크톱이나 더 높은 권한 앱을 일반 권한에서 조작하지 못합니다.

FHD 세션 유지 기능은 별도 클라이언트 PC에서 Microsoft RDP 컨트롤로 서버에 인증된 1920×1080 세션을 연결·유지합니다. 그 PC는 켜져 있고 로그인되어 있어야 합니다. Windows 비밀번호는 AI에 전달하지 않습니다. headless 브라우저는 데스크톱 입력과 독립적으로 동작합니다.

## 데이터와 업데이트

- `releases/<version>`: 소스와 버전별 가상환경
- `runtime`: 고정 uv/Python/Chromium
- `shared/config`: 서버 설정
- `shared/secret`: 기존 고정 토큰
- `shared/data`: 승인/OAuth DB, 스위치 선택, 브라우저 프로필
- `shared/logs`: 도구명·peer IP·시각·결과 감사 기록 (입력 내용·토큰·화면은 기록하지 않음)

설치 소유자 계정으로 업데이트합니다. `update.ps1 -InstallDir ... -PackagePath ...`는 체크섬/manifest 확인 후 새 버전을 별도 설치하고 전환합니다. 설정·승인·토큰은 유지됩니다. DB 스키마가 추가된 버전으로 업데이트한 뒤에는 DB 백업과 구버전 호환성을 고려해 롤백합니다. 기본 제거는 설정/인증 데이터를 보존합니다. `-RemoveData`는 이를 삭제하므로 새 등록이 필요합니다.

브라우저 프로필과 인증 DB는 개인 데이터를 포함할 수 있습니다. GitHub에 올리는 파일은 소스·테스트·예시 설정만이며 `shared`·런타임·실제 서버 설정은 포함하지 않습니다.
