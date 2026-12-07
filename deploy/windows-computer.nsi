Unicode true
!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
Name "Windows Computer MCP 0.4.5 Preview"
OutFile "${OUTPUT_EXE}"
InstallDir "C:\MCP\WindowsComputer"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
ShowInstDetails show
Var AccountInput
Var TlsInput
Var TlsValue
Var AccountCount
Var RuntimeSid
Var Mode
Var ServerRadio
Var ClientRadio
Var NameInput
Var BindValue
Var NameValue
Var AddressCount
Var AddressPage
Var AddressInfo
Var AddressPrev
Var AddressNext
Var Address1
Var Address2
Var Address3
Var Address4
Var Address5
Var Address6
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
Page custom SettingsPage SettingsLeave
Page custom AccountPage AccountLeave
Page custom NetworkPage NetworkLeave
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "이 설치의 관리 창, MCP 연결 프로그램과 FHD 도우미를 자동으로 강제 종료하고 제거합니다. 진행 중인 작업과 RDP 연결은 끊길 수 있습니다.$\r$\n$\r$\n서버 설정과 인증 정보는 보존합니다."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Korean"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Windows x64가 필요합니다."
    Abort
  ${EndIf}
  StrCpy $Mode "server"
  StrCpy $TlsValue 1
  ReadEnvStr $NameValue "COMPUTERNAME"
FunctionEnd

Function SettingsPage
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateRadioButton} 0 0 48% 12u "서버 설치 / 업그레이드"
  Pop $ServerRadio
  ${NSD_Check} $ServerRadio
  ${NSD_CreateRadioButton} 50% 0 48% 12u "AI 연결 / FHD 도우미만 설치"
  Pop $ClientRadio
  ${NSD_CreateLabel} 0 22u 100% 12u "서버 이름"
  Pop $0
  ${NSD_CreateText} 0 36u 100% 14u "$NameValue"
  Pop $NameInput
  ${NSD_CreateCheckbox} 0 58u 100% 14u "Tailscale 호스트 이름으로 HTTPS 구성 (권장)"
  Pop $TlsInput
  ${NSD_SetState} $TlsInput $TlsValue
  ${NSD_CreateLabel} 0 78u 100% 90u "HTTPS를 선택하면 Tailscale IPv4 하나에만 바인딩합니다. 접속 주소는 https://장치.테일넷.ts.net:8765/mcp 형태이며 기존 LAN HTTP 주소는 닫힙니다.$\r$\n$\r$\nTailscale 로그인 및 DNS 콘솔의 HTTPS 인증서 활성화가 필요합니다. 인증서에 장치 이름이 공개되며 만료 전에 콘솔에서 갱신해야 합니다.$\r$\n$\r$\n선택 해제 시 기존 주소를 유지하거나 LAN HTTP 주소를 선택합니다. 신규 설치는 모든 IPv4(0.0.0.0/0)의 접속 신청을 허용합니다. 설치 후 콘솔에서 범위를 변경할 수 있습니다. 원격 제어는 OFF로 시작합니다."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function SettingsLeave
  ${NSD_GetState} $TlsInput $TlsValue
  ${NSD_GetState} $ClientRadio $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $Mode "client"
  ${Else}
    StrCpy $Mode "server"
  ${EndIf}
  ${NSD_GetText} $NameInput $NameValue
  ${If} $Mode == "server"
    ${If} $NameValue == ""
      MessageBox MB_ICONEXCLAMATION "서버 이름을 입력하세요."
      Abort
    ${EndIf}
  ${EndIf}
FunctionEnd


Function AccountPage
  ${If} $Mode == "client"
    Abort
  ${EndIf}
  IfFileExists "$INSTDIR\installation.json" 0 +2
    Abort
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File /oname=discover-accounts.ps1 "${PAYLOAD}\scripts\discover-accounts.ps1"
  ${DisableX64FSRedirection}
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\discover-accounts.ps1" -OutputPath "$PLUGINSDIR\accounts.ini"'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "Windows 계정 목록을 가져오지 못했습니다. 로컬 관리자 권한을 확인하세요."
    Abort
  ${EndIf}
  ReadINIStr $AccountCount "$PLUGINSDIR\accounts.ini" "Accounts" "Count"
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0 0 100% 24u "화면 제어와 RDP 로그인에 사용할 Windows 계정"
  Pop $0
  ${NSD_CreateDropList} 0 32u 100% 100u ""
  Pop $AccountInput
  StrCpy $1 0
  ${DoWhile} $1 < $AccountCount
    ReadINIStr $2 "$PLUGINSDIR\accounts.ini" "Account$1" "Label"
    ${NSD_CB_AddString} $AccountInput "$2"
    IntOp $1 $1 + 1
  ${Loop}
  ReadINIStr $2 "$PLUGINSDIR\accounts.ini" "Account0" "Label"
  ${NSD_CB_SelectString} $AccountInput "$2"
  ${NSD_CreateLabel} 0 64u 100% 94u "선택한 계정으로 Windows에 로그인하면 서버와 트레이가 자동으로 시작됩니다.$\r$\n$\r$\n이 설치기는 계정 암호를 저장하거나 자동 로그인을 켜지 않습니다. FHD RDP 유지 기능에는 별도 PC에서 같은 계정으로 연결해야 합니다. 기존 설치의 실행 계정은 업그레이드 시 유지됩니다."
  Pop $0
  nsDialogs::Show
FunctionEnd
Function AccountLeave
  ${NSD_GetText} $AccountInput $0
  StrCpy $RuntimeSid ""
  StrCpy $1 0
  ${DoWhile} $1 < $AccountCount
    ReadINIStr $2 "$PLUGINSDIR\accounts.ini" "Account$1" "Label"
    ${If} $0 == $2
      ReadINIStr $RuntimeSid "$PLUGINSDIR\accounts.ini" "Account$1" "Sid"
    ${EndIf}
    IntOp $1 $1 + 1
  ${Loop}
  ${If} $RuntimeSid == ""
    MessageBox MB_ICONEXCLAMATION "Windows 계정을 선택하세요."
    Abort
  ${EndIf}
FunctionEnd

!macro SaveAddress SLOT HANDLE
  IntOp $1 $AddressPage + ${SLOT}
  ${If} $1 < $AddressCount
    ${NSD_GetState} ${HANDLE} $2
    WriteINIStr "$PLUGINSDIR\addresses.ini" "IP$1" "Selected" "$2"
  ${EndIf}
!macroend
Function SaveAddresses
  !insertmacro SaveAddress 0 $Address1
  !insertmacro SaveAddress 1 $Address2
  !insertmacro SaveAddress 2 $Address3
  !insertmacro SaveAddress 3 $Address4
  !insertmacro SaveAddress 4 $Address5
  !insertmacro SaveAddress 5 $Address6
FunctionEnd

!macro ShowAddress SLOT HANDLE
  IntOp $1 $AddressPage + ${SLOT}
  ${If} $1 < $AddressCount
    ReadINIStr $2 "$PLUGINSDIR\addresses.ini" "IP$1" "Label"
    ${NSD_SetText} ${HANDLE} "$2"
    ReadINIStr $2 "$PLUGINSDIR\addresses.ini" "IP$1" "Selected"
    ${NSD_SetState} ${HANDLE} $2
    ShowWindow ${HANDLE} ${SW_SHOW}
  ${Else}
    ShowWindow ${HANDLE} ${SW_HIDE}
  ${EndIf}
!macroend
Function ShowAddresses
  !insertmacro ShowAddress 0 $Address1
  !insertmacro ShowAddress 1 $Address2
  !insertmacro ShowAddress 2 $Address3
  !insertmacro ShowAddress 3 $Address4
  !insertmacro ShowAddress 4 $Address5
  !insertmacro ShowAddress 5 $Address6
  EnableWindow $AddressPrev 1
  EnableWindow $AddressNext 1
  ${If} $AddressPage == 0
    EnableWindow $AddressPrev 0
  ${EndIf}
  IntOp $1 $AddressPage + 6
  ${If} $1 >= $AddressCount
    EnableWindow $AddressNext 0
  ${EndIf}
  ${If} $AddressCount == 0
    ${NSD_SetText} $AddressInfo "사용 가능한 IPv4가 없습니다. 네트워크 연결 후 뒤로 갔다가 다시 진행하세요."
  ${Else}
    IntOp $1 $AddressPage + 1
    ${NSD_SetText} $AddressInfo "총 $AddressCount개 주소 · $1번부터 표시 · 최대 9개 선택"
  ${EndIf}
FunctionEnd
Function PreviousAddresses
  Pop $0
  Call SaveAddresses
  IntOp $AddressPage $AddressPage - 6
  Call ShowAddresses
FunctionEnd
Function NextAddresses
  Pop $0
  Call SaveAddresses
  IntOp $AddressPage $AddressPage + 6
  Call ShowAddresses
FunctionEnd
Function NetworkPage
  ${If} $TlsValue == ${BST_CHECKED}
    Abort
  ${EndIf}
  ${If} $Mode == "client"
    Abort
  ${EndIf}
  IfFileExists "$INSTDIR\installation.json" 0 +2
    Abort
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File /oname=discover-addresses.ps1 "${PAYLOAD}\scripts\discover-addresses.ps1"
  ${DisableX64FSRedirection}
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\discover-addresses.ps1" -OutputPath "$PLUGINSDIR\addresses.ini"'
  Pop $0
  StrCpy $AddressCount 0
  ${If} $0 == 0
    ReadINIStr $AddressCount "$PLUGINSDIR\addresses.ini" "Network" "Count"
  ${EndIf}
  StrCpy $AddressPage 0
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0 0 100% 18u "MCP 접속을 받을 이 PC의 IPv4 주소를 선택하세요."
  Pop $0
  ${NSD_CreateCheckbox} 0 22u 100% 14u ""
  Pop $Address1
  ${NSD_CreateCheckbox} 0 39u 100% 14u ""
  Pop $Address2
  ${NSD_CreateCheckbox} 0 56u 100% 14u ""
  Pop $Address3
  ${NSD_CreateCheckbox} 0 73u 100% 14u ""
  Pop $Address4
  ${NSD_CreateCheckbox} 0 90u 100% 14u ""
  Pop $Address5
  ${NSD_CreateCheckbox} 0 107u 100% 14u ""
  Pop $Address6
  ${NSD_CreateButton} 0 128u 45u 16u "이전 주소"
  Pop $AddressPrev
  ${NSD_OnClick} $AddressPrev PreviousAddresses
  ${NSD_CreateButton} 50u 128u 45u 16u "다음 주소"
  Pop $AddressNext
  ${NSD_OnClick} $AddressNext NextAddresses
  ${NSD_CreateLabel} 0 150u 100% 28u ""
  Pop $AddressInfo
  Call ShowAddresses
  nsDialogs::Show
FunctionEnd
Function NetworkLeave
  Call SaveAddresses
  StrCpy $BindValue ""
  StrCpy $0 0
  StrCpy $3 0
  ${DoWhile} $0 < $AddressCount
    ReadINIStr $1 "$PLUGINSDIR\addresses.ini" "IP$0" "Selected"
    ${If} $1 == ${BST_CHECKED}
      ReadINIStr $2 "$PLUGINSDIR\addresses.ini" "IP$0" "Address"
      ${If} $BindValue == ""
        StrCpy $BindValue "$2"
      ${Else}
        StrCpy $BindValue "$BindValue,$2"
      ${EndIf}
      IntOp $3 $3 + 1
    ${EndIf}
    IntOp $0 $0 + 1
  ${Loop}
  ${If} $3 < 1
  ${OrIf} $3 > 9
    MessageBox MB_ICONEXCLAMATION "수신할 IPv4 주소를 1개 이상, 최대 9개 선택하세요."
    Abort
  ${EndIf}
FunctionEnd

Section "Install"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\payload"
  File /r "${PAYLOAD}\*.*"
  FileOpen $0 "$PLUGINSDIR\setup.ini" w
  FileWriteWord $0 0xFEFF
  FileClose $0
  WriteINIStr "$PLUGINSDIR\setup.ini" "Setup" "InstallDir" "$INSTDIR"
  WriteINIStr "$PLUGINSDIR\setup.ini" "Setup" "Mode" "$Mode"
  WriteINIStr "$PLUGINSDIR\setup.ini" "Setup" "TailscaleHttps" "$TlsValue"
  WriteINIStr "$PLUGINSDIR\setup.ini" "Setup" "BindAddresses" "$BindValue"
  WriteINIStr "$PLUGINSDIR\setup.ini" "Setup" "ServerName" "$NameValue"
  WriteINIStr "$PLUGINSDIR\setup.ini" "Setup" "RuntimeSid" "$RuntimeSid"
  ${DisableX64FSRedirection}
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\payload\scripts\setup-host.ps1" -SettingsFile "$PLUGINSDIR\setup.ini"'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "설치에 실패했습니다. 위 상세 로그를 확인하세요."
    Abort
  ${EndIf}
  SetShellVarContext current
  Delete "$SMPROGRAMS\Windows Computer MCP\Agent 등록 도우미.lnk"
  SetOutPath "$INSTDIR\tools\0.4.5"
  File /r "${APP_DIR}\*.*"
  SetOutPath "$INSTDIR\maintenance"
  File "${PAYLOAD}\scripts\common.ps1"
  File "${PAYLOAD}\scripts\gui-uninstall.ps1"
  File "${PAYLOAD}\scripts\uninstall.ps1"
  File "${PAYLOAD}\scripts\stop.ps1"
  WriteINIStr "$INSTDIR\gui-install.ini" "Product" "Name" "windows-computer-mcp"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  SetShellVarContext current
  CreateDirectory "$SMPROGRAMS\Windows Computer MCP"
  CreateShortcut "$SMPROGRAMS\Windows Computer MCP\FHD 세션 유지.lnk" "$INSTDIR\tools\0.4.5\WindowsComputerManager.exe" "sessions"
  ${If} $Mode == "server"
    SetShellVarContext all
    CreateDirectory "$SMPROGRAMS\Windows Computer MCP"
    CreateShortcut "$SMPROGRAMS\Windows Computer MCP\서버 설정.lnk" "$INSTDIR\tools\0.4.5\WindowsComputerManager.exe" 'manager --config "$INSTDIR\shared\config\server.json"'
    nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\payload\scripts\finish-setup.ps1" -InstallDir "$INSTDIR" -Server'
    Pop $0
    SetShellVarContext current
    ${If} $0 != 0
      MessageBox MB_ICONEXCLAMATION "설치되었습니다. 자동 시작에 실패했으므로 시작 메뉴의 서버 설정을 실행하세요."
    ${EndIf}
  ${EndIf}
  CreateShortcut "$SMPROGRAMS\Windows Computer MCP\제거.lnk" "$INSTDIR\Uninstall.exe"
  SetRegView 64
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\WindowsComputerMCP" "DisplayName" "Windows Computer MCP 0.4.5 Preview"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\WindowsComputerMCP" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section "Uninstall"
  ${DisableX64FSRedirection}
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\maintenance\gui-uninstall.ps1" -InstallDir "$INSTDIR"'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "제거하지 못했습니다. 상세 오류 창과 LocalAppData의 WindowsComputerMCP\logs\uninstall.log를 확인하세요. 파일을 사용하는 프로그램을 닫은 뒤 다시 시도할 수 있습니다."
    Abort
  ${EndIf}
  Delete "$INSTDIR\gui-install.ini"
  Delete "$INSTDIR\Uninstall.exe"
  SetShellVarContext current
  Delete "$SMPROGRAMS\Windows Computer MCP\Agent 등록 도우미.lnk"
  Delete "$SMPROGRAMS\Windows Computer MCP\FHD 세션 유지.lnk"
  Delete "$SMPROGRAMS\Windows Computer MCP\서버 설정.lnk"
  Delete "$SMPROGRAMS\Windows Computer MCP\제거.lnk"
  RMDir "$SMPROGRAMS\Windows Computer MCP"
  SetShellVarContext all
  Delete "$SMPROGRAMS\Windows Computer MCP\서버 설정.lnk"
  RMDir "$SMPROGRAMS\Windows Computer MCP"
  SetRegView 64
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\WindowsComputerMCP"
SectionEnd
