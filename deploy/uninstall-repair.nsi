Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
Name "Windows Computer MCP 제거 복구 v4"
OutFile "${OUTPUT_EXE}"
InstallDir "C:\MCP\WindowsComputer"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
ShowInstDetails show
!define MUI_WELCOMEPAGE_TITLE "Windows Computer MCP 제거 복구 v4"
!define MUI_WELCOMEPAGE_TEXT "제거가 중단된 기존 설치의 제거 스크립트를 복구합니다.$\r$\n$\r$\n제거 시 이 설치의 관리 창, MCP 연결 프로그램, FHD 도우미를 자동으로 강제 종료합니다. 진행 중인 원격 작업과 RDP 연결은 끊길 수 있습니다.$\r$\n$\r$\n설정·토큰·프로필은 보존합니다. 다음 화면에서 기존 설치 폴더를 선택하세요."
!define MUI_FINISHPAGE_RUN "$INSTDIR\Uninstall.exe"
!define MUI_FINISHPAGE_RUN_TEXT "기존 프로그램 제거 다시 실행"
!define MUI_FINISHPAGE_TEXT "제거 스크립트를 갱신했습니다. 아래 체크를 유지하고 마침을 누르면 제거를 다시 실행합니다.$\r$\n$\r$\n실패하면 기존 공통 안내 외에 상세 오류창이 표시되고 LocalAppData의 WindowsComputerMCP\logs\uninstall.log에 기록됩니다."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "Korean"
Section "Repair"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\repair"
  File "${SCRIPTS}\common.ps1"
  File "${SCRIPTS}\stop.ps1"
  File "${SCRIPTS}\uninstall.ps1"
  File "${SCRIPTS}\gui-uninstall.ps1"
  File "${SCRIPTS}\repair-uninstaller.ps1"
  ${DisableX64FSRedirection}
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\repair\repair-uninstaller.ps1" -InstallDir "$INSTDIR"'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "복구하지 못했습니다. 설치 경로와 계정을 확인하고 상세 로그를 확인하세요."
    Abort
  ${EndIf}
SectionEnd
