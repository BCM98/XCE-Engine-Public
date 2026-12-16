Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "media.nsh"
!define PRODUCT "XCE Public 4.3.0-preview.4"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\XCE-Public-4.3-p4"
!define SLOT "XCE-Public-4.3-p4"
!define MUI_ICON "setup.ico"
!define MUI_UNICON "media/xce.ico"
!define MUI_ABORTWARNING
!define MUI_LANGDLL_ALLLANGUAGES
Name "${PRODUCT}"
OutFile "XCE-4.3.0-preview.4-Windows-x64-Unsigned-Setup.exe"
InstallDir "$LOCALAPPDATA\${SLOT}"
RequestExecutionLevel user
ManifestSupportedOS all
SetCompressor /SOLID lzma
SetCompressorDictSize 16
SetDateSave off
CRCCheck force
ShowInstDetails show
ShowUninstDetails show
VIProductVersion 4.3.0.4
VIAddVersionKey /LANG=1033 "FileVersion" "4.3.0.4"
VIAddVersionKey /LANG=1033 "ProductVersion" "4.3.0-preview.4"
VIAddVersionKey /LANG=1033 "ProductName" "XCE Public"
VIAddVersionKey /LANG=1033 "FileDescription" "XCE public unsigned manual preview"
VIAddVersionKey /LANG=1033 "LegalCopyright" "XCE Contributors"
!define MUI_WELCOMEPAGE_TITLE "${PRODUCT}"
!define MUI_WELCOMEPAGE_TEXT "$(PreviewNotice)"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Vietnamese"
!insertmacro MUI_LANGUAGE "SimpChinese"
LangString PreviewNotice ${LANG_ENGLISH} "Unsigned test build for Windows x64. Install for the current user, without administrator privileges. No PATH changes, no automatic updates. Open XCE from Start after setup. Additional Factory tools require separate approval."
LangString PreviewNotice ${LANG_VIETNAMESE} "Bản thử chưa ký số cho Windows x64. Chỉ cài cho tài khoản hiện tại, không dùng quyền quản trị, không đổi PATH, không tự cập nhật. Sau khi cài, mở XCE từ menu Start. Công cụ Factory bổ sung cần được duyệt riêng."
LangString PreviewNotice ${LANG_SIMPCHINESE} "Windows x64 未签名测试版本。仅为当前用户安装，无需管理员权限。不修改 PATH，不自动更新。完成后请从开始菜单打开 XCE。额外的 Factory 工具需要单独批准。"
LangString SetupError ${LANG_ENGLISH} "XCE setup failed. Check the download, account, available storage and existing installation. Error: $0"
LangString SetupError ${LANG_VIETNAMESE} "Chưa cài được XCE. Kiểm tra bộ cài, tài khoản, dung lượng và bản cài cũ. Mã lỗi: $0"
LangString SetupError ${LANG_SIMPCHINESE} "无法完成安装。请检查安装程序、当前账户、磁盘空间和现有安装。错误代码：$0"
!macro UserCheck
  SetShellVarContext current
  SetRegView 64
  StrCpy $INSTDIR "$LOCALAPPDATA\${SLOT}"
  System::Call "shell32::IsUserAnAdmin() i .r0"
  ${If} $0 != 0
    SetErrorLevel 51
    Quit
  ${EndIf}
!macroend
Function .onInit
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/XCE-UPDATE-1" $R1
  ${IfNot} ${Errors}
    SetErrorLevel 52
    Quit
  ${EndIf}
  ${IfNot} ${RunningX64}
    SetErrorLevel 53
    Quit
  ${EndIf}
  !insertmacro UserCheck
  IfSilent done
  !insertmacro MUI_LANGDLL_DISPLAY
  done:
FunctionEnd
Function un.onInit
  !insertmacro UserCheck
  ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
  ${If} $0 != $INSTDIR
    SetErrorLevel 54
    Quit
  ${EndIf}
  ReadRegStr $LANGUAGE HKCU "${KEY}" "UILanguage"
FunctionEnd
Section "XCE" MainSection
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "prepare.py"
  !insertmacro CompleteMedia
  SetOutPath "$PLUGINSDIR"
  nsExec::ExecToStack /TIMEOUT=400000 '"$PLUGINSDIR\media\runtime\python.exe" -I -B -X utf8 "$PLUGINSDIR\prepare.py" "${PIN}" "$INSTDIR" "${COMMIT}"'
  Pop $0
  Pop $1
  ${If} $0 != "0"
    MessageBox MB_OK|MB_ICONSTOP "$(SetupError)" /SD IDOK
    SetErrorLevel 55
    Abort
  ${EndIf}
  ClearErrors
  SetOutPath "$INSTDIR\app"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${PRODUCT}.lnk" "$INSTDIR\app\runtime\python.exe" '-I -B -X utf8 "$INSTDIR\app\start.py" launcher' "$INSTDIR\app\xce.ico" 0
  CreateShortcut "$DESKTOP\${PRODUCT}.lnk" "$INSTDIR\app\runtime\python.exe" '-I -B -X utf8 "$INSTDIR\app\start.py" launcher' "$INSTDIR\app\xce.ico" 0
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${PRODUCT} (Unsigned)"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\app\xce.ico,0"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "4.3.0-preview.4"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegStr HKCU "${KEY}" "UILanguage" "$LANGUAGE"
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${KEY}" "EstimatedSize" ${SIZE_KB}
  IfErrors 0 complete
  SetErrorLevel 56
  Abort
  complete:
  SetErrorLevel 0
SectionEnd
!macro NoJunction DIR
  System::Call 'kernel32::GetFileAttributesW(w "${DIR}") i .r0'
  ${If} $0 != -1
    IntOp $0 $0 & 0x400
    ${If} $0 != 0
      SetErrorLevel 57
      Abort
    ${EndIf}
  ${EndIf}
!macroend
Section "Uninstall"
  SetOutPath "$TEMP"
  !insertmacro NoJunction "$LOCALAPPDATA"
  !insertmacro NoJunction "$INSTDIR"
  !insertmacro RemoveMedia
  Delete "$SMPROGRAMS\${PRODUCT}.lnk"
  Delete "$DESKTOP\${PRODUCT}.lnk"
  DeleteRegKey HKCU "${KEY}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  SetErrorLevel 0
SectionEnd
