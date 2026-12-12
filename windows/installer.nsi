Unicode true
!include MUI2.nsh

!define PRODUCT "自选歌单"
!define VERSION "2.1.0"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\CloudMusicBiu"

Name "${PRODUCT}"
OutFile "${PACKAGE_OUT}"
InstallDir "$LOCALAPPDATA\Programs\CloudMusicBiu"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID zlib
VIProductVersion "2.1.0.0"
VIAddVersionKey /LANG=2052 "ProductName" "${PRODUCT}"
VIAddVersionKey /LANG=2052 "FileDescription" "${PRODUCT} 安装程序"
VIAddVersionKey /LANG=2052 "FileVersion" "${VERSION}"

!define MUI_ICON "${APP_FILES}\runtime\app.ico"
!define MUI_UNICON "${APP_FILES}\runtime\app.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\CloudMusicBiu.exe"
!define MUI_FINISHPAGE_RUN_TEXT "启动自选歌单"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

!macro RequireClosed prefix
Function ${prefix}.onInit
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\CloudMusicBiuPackaged") p .r0'
  StrCmp $0 0 closed
  System::Call 'kernel32::CloseHandle(p r0)'
  MessageBox MB_OK|MB_ICONEXCLAMATION "请先关闭正在运行的播放器。" /SD IDOK
  SetErrorLevel 2
  Abort
  closed:
FunctionEnd
!macroend

!insertmacro RequireClosed ""
!insertmacro RequireClosed "un"

Section "安装"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${APP_FILES}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  Delete "$SMPROGRAMS\网易云 × Biu.lnk"
  CreateShortcut "$SMPROGRAMS\自选歌单.lnk" "$INSTDIR\CloudMusicBiu.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\CloudMusicBiu.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  SetOutPath "$LOCALAPPDATA"
  Delete "$SMPROGRAMS\自选歌单.lnk"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  Delete "$INSTDIR\CloudMusicBiu.exe"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\runtime"
  RMDir "$INSTDIR"
SectionEnd
