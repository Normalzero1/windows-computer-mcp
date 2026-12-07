# 문제 해결

오류가 발생한 PC와 단계를 먼저 구분합니다. 서버의 수신/Windows 세션 오류와 클라이언트 브리지의 실행 오류는 서로 다른 경로입니다.

| 증상 | 우선 확인 | 다음 단계 |
| --- | --- | --- |
| `CONNECTION_CLOSED`와 EXE `CommandNotFoundException` | 클라이언트의 실제 EXE 위치 | 경로 수정 또는 HTTPS 직접 연결 |
| 브리지 EXE는 있으나 시작 직후 종료 | `_internal` 동봉 여부, 클라이언트 stderr | 전체 클라이언트 폴더로 다시 배치 |
| HTTP 403 | 실제 peer IP, 신청 접수, 현재 저장된 허용 범위 | 범위 저장 후 다시 신청 |
| HTTP 401 / authentication required | 같은 서버 URL, 기존 Bearer 헤더, OAuth 로그인 상태 | 인증 방식을 확인하고 해당 클라이언트에서 로그인 |
| 연결은 되지만 `SERVER_OFF` | 서버 콘솔의 원격 사용 스위치 | 관리자가 ON으로 전환 |
| `IN_USE` | 다른 MCP 세션이 제어권 소유 | 현재 작업 종료 또는 관리자 회수 |
| `DESKTOP_UNAVAILABLE` | 서버 실행 계정의 로그인·잠금·데스크톱 | 해당 계정의 사용 가능한 콘솔/RDP 화면 확보 |

## 브리지 파일을 찾지 못함

**AI를 실행하는 PC**에서 확인합니다.

```powershell
Test-Path -LiteralPath 'C:\MCP\Client\WindowsComputerBridge.exe'
& 'C:\MCP\Client\WindowsComputerBridge.exe' --help
```

`C:\MCP\Client`는 복사 경로 예시입니다. NSIS로 설치했다면 `<설치 폴더>\tools\0.4.5\WindowsComputerBridge.exe`를 사용합니다. EXE만 복사하지 말고 `_internal`을 포함한 전체 빌드 폴더를 유지하세요. Claude 오류 화면의 Command와 실제 파일 위치가 일치해야 합니다.

HTTPS 서버라면 README의 직접 HTTP 전송 등록으로 브리지를 생략할 수 있습니다. 기존 stdio 등록을 수정할 때는 해당 등록의 범위(user/local/project)를 확인합니다. 다른 범위의 같은 이름이 남아 있으면 먼저 선택되는 설정을 확인하세요.

## 접속 허용 범위를 저장했는데 403

설정이 현재 서버의 콘솔에 저장되었는지, 실제 접속 URL이 그 서버를 가리키는지 확인합니다. 신청 접수가 수동으로 닫혀 있으면 범위만 저장해도 다시 열리지 않습니다. `0.0.0.0/0`은 애플리케이션의 IPv4 범위 검사에 적용되며 다른 방화벽·Tailscale 접근 정책을 바꾸지 않습니다.

프록시를 통과하면 서버가 보는 소켓 IP가 예상과 다를 수 있습니다. 지원하는 직접 연결 경로로 확인합니다. `X-Forwarded-For`로 허용 검사를 바꿀 수 없습니다.

## 재시작 후 다시 인증을 요청함

스위치 복원, MCP 재연결, OAuth 로그인은 별도 상태입니다. 서버의 ON 선택이 저장되어도 클라이언트가 인증 정보를 잃어버린 경우 자동으로 다시 등록되지 않습니다.

Codex에서는 README의 파일 저장 설정을 **로그인 전에** 적용하고, 동일한 Windows 사용자·`CODEX_HOME`·서버 URL을 사용하는지 확인합니다. Claude HTTPS 직접 연결과 로컬 브리지는 서로 다른 자격 증명 저장소를 사용합니다. 만료·폐기·분실로 새 신청이 필요하면 사용하지 않은 닉네임을 선택합니다.

## 로그와 확인 명령

서버에서:

```powershell
Get-Content -LiteralPath 'C:\MCP\WindowsComputer\shared\logs\server.err.log' -Tail 60
Get-Content -LiteralPath 'C:\MCP\WindowsComputer\shared\logs\audit.jsonl' -Tail 10
```

설치기에 따라 앱 시작 실패는 `%LOCALAPPDATA%\WindowsComputerMCP\logs\gui.log`에도 기록됩니다. Claude stdio 실패는 Claude가 표시하는 MCP 로그 경로의 stderr를 확인합니다. 브리지의 `--help` 실패부터 해결한 뒤 원격 연결을 검사하세요.

진단 도구:

```powershell
.\scripts\doctor.ps1 -InstallDir 'C:\MCP\WindowsComputer'
```

`verify-client.ps1`의 `-TokenFile` 검사는 기존 고정 토큰 연결용입니다. OAuth 로그인과 같은 검사로 해석하지 않습니다. 이슈에 로그를 첨부할 때 토큰·인증 코드·개인 화면은 제거하고 필요한 오류 부분만 남깁니다.
