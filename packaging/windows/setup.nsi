Unicode true
!include "MUI2.nsh"

Name "queuetie"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\queuetie"
RequestExecutionLevel user
BrandingText "queuetie · render manager for creatives"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "queuetie"
VIAddVersionKey "FileDescription" "queuetie setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "queuetie"

!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Install queuetie"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${SUITE_SOURCE}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\queuetie"
  Delete "$SMPROGRAMS\queuetie\queuetie Manager.lnk"
  Delete "$SMPROGRAMS\queuetie\queuetie Worker.lnk"
  IfFileExists "$INSTDIR\queuetie.exe" native_shortcut console_shortcut
  native_shortcut:
    CreateShortcut "$SMPROGRAMS\queuetie\queuetie.lnk" "$INSTDIR\queuetie.exe"
    Goto shortcut_done
  console_shortcut:
    CreateShortcut "$SMPROGRAMS\queuetie\queuetie.lnk" "$INSTDIR\Start-queuetie-manager.cmd"
  shortcut_done:
  CreateShortcut "$SMPROGRAMS\queuetie\Setup Guide.lnk" "$INSTDIR\Read Me.txt"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\queuetie" "DisplayName" "queuetie"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\queuetie" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\queuetie" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\queuetie" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\queuetie" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\queuetie\queuetie.lnk"
  SetShellVarContext current
  Delete "$SMPROGRAMS\queuetie\queuetie Manager.lnk"
  Delete "$SMPROGRAMS\queuetie\queuetie Worker.lnk"
  Delete "$SMPROGRAMS\queuetie\Setup Guide.lnk"
  RMDir "$SMPROGRAMS\queuetie"
  RMDir /r "$INSTDIR\Runtime"
  ReadRegStr $0 HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "queuetie"
  StrCmp $0 '"$INSTDIR\queuetie.exe" --background' 0 +2
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "queuetie"
  Delete "$INSTDIR\queuetie.exe"
  Delete "$INSTDIR\Start-queuetie-manager.cmd"
  Delete "$INSTDIR\Start-queuetie-worker.cmd"
  Delete "$INSTDIR\Read Me.txt"
  Delete "$INSTDIR\Install in Blender.zip"
  Delete "$INSTDIR\Queuetie for After Effects.jsx"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\queuetie"
SectionEnd
