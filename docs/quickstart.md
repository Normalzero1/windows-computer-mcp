# 빠른 시작

## 1. 조작할 PC에 서버 준비

Windows Server 2022 Desktop Experience 또는 Windows 11 x64에서 시작합니다. 이번 공개본은 0.4.5 소스이므로 [빌드 안내](build.md)로 manifest가 포함된 배포 ZIP을 만드세요. GitHub에서 받은 체크아웃 ZIP을 곧바로 설치 스크립트에 넘기지 않습니다.

검증된 ZIP을 별도 폴더에 풀고 README의 PowerShell 설치 명령을 실행합니다. 서버의 실제 IPv4와 설치 소유자·Windows 실행 계정을 확인하세요. HTTPS를 사용할 때는 서버에서 Tailscale에 로그인한 뒤 해당 장치의 호스트 이름과 인증서를 구성합니다.

설치·호스트 설정·로그온 작업 등록 후 선택한 계정으로 서버를 시작합니다. 소스 실행 및 HTTPS 구성 방법은 [운영 안내](operations.md)와 `scripts/configure-tailscale-https.ps1`을 참고하세요.

## 2. 서버 콘솔 설정

작업 표시줄 우측 하단의 트레이 아이콘을 눌러 설정을 엽니다. 아래 항목을 확인합니다.

1. 현재 접속 주소: 예시가 아닌 이 서버가 표시하는 실제 URL을 사용합니다.
2. 접속 허용 범위: 원하는 IP/CIDR를 저장합니다. `0.0.0.0/0`은 모든 IPv4입니다.
3. 신청 접수: 열려 있어야 새로운 클라이언트가 신청할 수 있습니다.
4. 원격 사용: 새 설치는 OFF입니다. 승인된 AI가 제어권을 얻도록 하려면 ON으로 바꿉니다.

허용 범위만 바꾸면 저장 즉시 적용됩니다. 수신 주소·포트를 바꾸면 별도로 재시작합니다.

## 3. AI를 실행하는 PC에서 등록

HTTPS 직접 연결을 우선 사용합니다. 아래 예시 호스트를 실제 서버 URL로 바꾸세요.

### Claude Code

```powershell
claude mcp add --transport http --scope user windows-computer https://windows-mcp.example-tailnet.ts.net:8765/mcp
```

Claude를 시작한 뒤 `/mcp`에서 해당 서버를 선택하고 인증합니다. 브라우저에서 사용하지 않은 닉네임으로 신청합니다. 서버 콘솔에서 그 닉네임과 접속 정보를 확인하고 승인합니다.

### Codex

클라이언트 PC의 `%USERPROFILE%\.codex\config.toml` 맨 위, 첫 `[섹션]`보다 앞에 다음을 넣습니다. `CODEX_HOME`을 쓴다면 해당 폴더를 사용합니다. 같은 키가 이미 있으면 값을 교체합니다.

```toml
mcp_oauth_credentials_store = "file"
```

```powershell
codex mcp add windows-computer --url https://windows-mcp.example-tailnet.ts.net:8765/mcp
codex mcp login windows-computer
```

신청·승인 후 Codex를 종료하고 다시 실행해 `/mcp`를 확인합니다. 이 설정은 해당 Codex의 MCP OAuth 저장 방식에 적용됩니다. 인증 정보가 든 `.credentials.json`을 공유하지 않습니다.

### HTTP 전용 서버

[브리지 안내](operations.md#http-호환-브리지)를 사용합니다. `WindowsComputerBridge.exe`와 `_internal`이 실제로 설치된 경로를 등록해야 합니다. HTTPS 직접 연결에는 이 파일이 필요하지 않습니다.

## 4. 첫 작업 확인

AI에게 “제어권을 얻고 열린 창 목록을 확인한 다음 반납해 줘”라고 요청합니다. 정상적인 순서는 `control_acquire` → `desktop_list_windows` → `control_release`입니다. 다른 세션이 소유 중이거나 OFF이면 진행하지 않습니다.

## 재부팅하면?

0.4.5부터 관리자가 고른 원격 사용 ON/OFF와 신청 접수 선택은 복원됩니다. 기존 MCP 세션과 사용권은 복원하지 않습니다. 서버는 설정된 Windows 계정의 **로그온 시** 시작하며, 자동 로그인을 구성하지 않습니다. OS 부팅·로그인·원격 사용 허용은 서로 다른 단계입니다.
