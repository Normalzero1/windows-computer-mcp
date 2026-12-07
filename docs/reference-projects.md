# 문서 구성에 참고한 프로젝트

확인일: 2026-12-08. 아래 저장소의 README를 직접 확인하여 설명 순서, 설치 구분, 연결 확인 및 문서 탐색 구성을 참고했습니다. 문구와 명령은 Windows Computer MCP의 현재 구현을 기준으로 작성했습니다. 각 프로젝트의 기능·성능·지원 버전을 이 프로젝트의 기능으로 표시하지 않습니다.

| 원본 README | 참고한 구성 | 이 프로젝트에 반영 |
| --- | --- | --- |
| [Microsoft Playwright MCP](https://github.com/microsoft/playwright-mcp/blob/main/README.md) | 요구 사항과 MCP 클라이언트별 연결 예제 | Claude/Codex 등록 구분, 빠른 시작, 실제 URL 교체 안내 |
| [CursorTouch Windows-MCP](https://github.com/CursorTouch/Windows-MCP/blob/main/README.md) | 지원 Windows·준비물·로그온 시작·절대 경로·언어별 안내 | 서버/Agent PC 역할표, Windows 세션 조건, 한/영 README, 경로 오류 해결 |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk/blob/main/README.md) | 짧은 소개와 예제, 상세 가이드로 이어지는 문서 허브 | README를 출발점으로 두고 운영·도구·빌드 문서 분리 |
| [GitHub MCP Server](https://github.com/github/github-mcp-server/blob/main/README.md) | 원격 서버와 로컬 서버 설치를 별도 경로로 설명 | HTTPS 직접 연결 우선, HTTP 호환 브리지의 위치와 용도 명시 |
| [Docker MCP Gateway](https://github.com/docker/mcp-gateway/blob/main/README.md) | 구성 요소·운영 역할·설정 관리 흐름 | 서버·클라이언트·선택 도우미 역할표, 운영 데이터 위치 설명 |
| [Anthropic Computer Use Demo](https://github.com/anthropics/claude-quickstarts/blob/main/computer-use-demo/README.md) | 데모 환경·화면 크기·실행 조건·예제의 적용 범위 | Preview/소스 공개 범위, Windows 데스크톱 조건과 FHD RDP 역할 구분 |
| [Browser MCP](https://github.com/BrowserMCP/mcp/blob/main/README.md) | 연결 구조와 사람의 승인 단계, 소스 빌드·업데이트 안내 | 닉네임 신청 → 승인 → 독점 제어권 흐름, 설치 파일과 설정 등록의 구분 |
| [Browser Use](https://github.com/browser-use/browser-use/blob/main/README.md) | 사용 목적별 시작 경로와 첫 실행 예제 | 직접 연결/브리지 선택, 처음 요청해 볼 작업, 고정 버전 유지 안내 |

## 적용할 때 구분한 점

- 이 프로젝트의 런타임·SDK 버전은 `uv.lock`을 기준으로 합니다. 다른 README의 최신 SDK 예제나 패키지 버전을 그대로 적용하지 않았습니다.
- 브라우저 확장, Docker 격리, 특정 LLM 모델, 클라우드 서비스는 각 참고 프로젝트의 구성입니다. Windows Computer MCP의 배포 조건은 해당 기능을 전제하지 않습니다.
- 공개 README에는 미확인 다운로드 수·성능 수치·CI 성공 배지를 넣지 않습니다. Preview 상태와 실제 검증 결과는 [검증 기록](validation.md)에 따로 적습니다.
- 참고 저장소는 문서 구성의 출처입니다. 이 프로젝트의 원래 구현과 의존성 라이선스는 [LICENSE](../LICENSE), [NOTICE](../NOTICE), 잠금 파일로 확인합니다.
