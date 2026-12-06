Unicode true
!ifndef APPVERSION
!searchparse /file "../VERSION" "" APPVERSION
!endif
VIProductVersion "${APPVERSION}.0"
VIAddVersionKey /LANG=2052 "ProductName" "定价AI"
VIAddVersionKey /LANG=2052 "ProductVersion" "${APPVERSION}"
VIAddVersionKey /LANG=2052 "FileDescription" "定价AI Windows x64 安装程序"
VIAddVersionKey /LANG=2052 "FileVersion" "${APPVERSION}"
VIAddVersionKey /LANG=2052 "LegalCopyright" "PricePilot 团队"
Name "定价AI"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\PricePilot"
RequestExecutionLevel user
SetCompressor /SOLID lzma
Icon "pricepilot.ico"
UninstallIcon "pricepilot.ico"
!include "MUI2.nsh"
!define MUI_FINISHPAGE_RUN "$INSTDIR\PricePilot.exe"
!define MUI_FINISHPAGE_RUN_TEXT "打开定价AI"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
Section
  SetOutPath "$INSTDIR"
  File /r "${STAGEDIR}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\定价AI.lnk" "$INSTDIR\PricePilot.exe" "" "$INSTDIR\app\pricepilot.ico" 0
  CreateShortcut "$SMPROGRAMS\定价AI.lnk" "$INSTDIR\PricePilot.exe" "" "$INSTDIR\app\pricepilot.ico" 0
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PricePilot" "DisplayName" "定价AI"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PricePilot" "DisplayVersion" "${APPVERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PricePilot" "DisplayIcon" "$INSTDIR\PricePilot.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PricePilot" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd
Section "Uninstall"
  Delete "$DESKTOP\定价AI.lnk"
  Delete "$SMPROGRAMS\定价AI.lnk"
  Delete "$INSTDIR\PricePilot.exe"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PricePilot"
SectionEnd
