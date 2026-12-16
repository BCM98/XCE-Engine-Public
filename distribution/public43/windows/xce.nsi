Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "media.nsh"
!define PRODUCT "XCE Public 4.3.0-preview.5"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\XCE-Public-4.3-p5"
!define SLOT "XCE-Public-4.3-p5"
!define MUI_ICON "setup.ico"
!define MUI_UNICON "media/xce.ico"
!define MUI_ABORTWARNING
!define MUI_LANGDLL_ALLLANGUAGES
Var PyRoot
Var PyExe
!define PYTHON_TRUST `$$ErrorActionPreference='Stop';$$PSModuleAutoLoadingPreference='None';Import-Module ([IO.Path]::Combine($$PSHOME,'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1'));$$d=[IO.DirectoryInfo]::new($$env:XCE_SETUP_PYROOT);if([IO.DriveInfo]::new($$d.Root.Name).DriveType -ne 'Fixed'){exit 40};for($$q=$$d;$$q;$$q=$$q.Parent){if($$q.Attributes -band 1024){exit 41}};foreach($$n in 'python.exe','python312.dll'){$$p=[IO.Path]::Combine($$d.FullName,$$n);if([IO.File]::GetAttributes($$p) -band 1024){exit 42};$$s=Get-AuthenticodeSignature -LiteralPath $$p;if($$s.Status -ne 'Valid' -or $$s.SignatureType -ne 'Authenticode' -or $$s.SignerCertificate.GetNameInfo('SimpleName',$$false) -cne 'Python Software Foundation'){exit 43}};exit 0`
Name "${PRODUCT}"
OutFile "XCE-4.3.0-preview.5-Windows-x64-Unsigned-Setup.exe"
InstallDir "$LOCALAPPDATA\${SLOT}"
RequestExecutionLevel user
ManifestSupportedOS all
SetCompressor /SOLID lzma
SetCompressorDictSize 16
SetDateSave off
CRCCheck force
ShowInstDetails show
ShowUninstDetails show
VIProductVersion 4.3.0.5
VIAddVersionKey /LANG=1033 "FileVersion" "4.3.0.5"
VIAddVersionKey /LANG=1033 "ProductVersion" "4.3.0-preview.5"
VIAddVersionKey /LANG=1033 "ProductName" "XCE Public"
VIAddVersionKey /LANG=1033 "FileDescription" "XCE public unsigned manual preview"
VIAddVersionKey /LANG=1033 "LegalCopyright" "XCE Contributors"
!define MUI_WELCOMEPAGE_TITLE "${PRODUCT}"
!define MUI_WELCOMEPAGE_TEXT "$(PreviewNotice)"
!insertmacro MUI_PAGE_WELCOME
!define MUI_LICENSEPAGE_CHECKBOX
!insertmacro MUI_PAGE_LICENSE "$(CoreConsent)"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Vietnamese"
!insertmacro MUI_LANGUAGE "SimpChinese"
LicenseLangString CoreConsent ${LANG_ENGLISH} "prerequisites-en.txt"
LicenseLangString CoreConsent ${LANG_VIETNAMESE} "prerequisites-vi.txt"
LicenseLangString CoreConsent ${LANG_SIMPCHINESE} "prerequisites-zh-Hans.txt"
LangString MissingPython ${LANG_ENGLISH} "Official Python.org Python 3.12 x64 is required in its standard user or system install folder. XCE will not run a PATH alias or an unverified Python. Open the official Python download page now? After installing Python separately, rerun this setup."
LangString MissingPython ${LANG_VIETNAMESE} "Cần Python 3.12 x64 chính thức từ Python.org, cài vào thư mục mặc định. XCE không chạy Python chưa xác minh hoặc lấy từ PATH. Mở trang tải chính thức ngay? Cài Python riêng rồi chạy lại bộ cài XCE."
LangString MissingPython ${LANG_SIMPCHINESE} "需要从 Python.org 安装官方 Python 3.12 x64，并使用默认安装路径。XCE 不会运行 PATH 中的别名或未验证的 Python。现在打开官方下载页？请单独安装 Python，然后重新运行 XCE 安装程序。"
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
  IfSilent no_interactive
  !insertmacro MUI_LANGDLL_DISPLAY
  Call FindPython
  ${If} $PyExe == ""
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "$(MissingPython)" IDNO no_interactive
    ExecShell "open" "https://www.python.org/downloads/release/python-31210/"
    Goto no_interactive
  ${EndIf}
  Return
  no_interactive:
  SetErrorLevel 59
  Quit
FunctionEnd
Function VerifyPython
  StrCpy $PyExe ""
  System::Call 'kernel32::SetEnvironmentVariableW(w "XCE_SETUP_PYROOT", w "$PyRoot") i .r0'
  StrCmp $0 0 done
  SetOutPath "$SYSDIR"
  nsExec::ExecToStack /TIMEOUT=35000 `"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "${PYTHON_TRUST}"`
  Pop $0
  Pop $1
  StrCmp $0 0 0 done
  IfFileExists "$PyRoot\python312._pth" done
  IfFileExists "$PyRoot\python._pth" done
  IfFileExists "$PyRoot\pyvenv.cfg" done
  nsExec::ExecToStack /TIMEOUT=12000 `"$PyRoot\python.exe" -I -S -B -c "import sys,sysconfig;raise SystemExit(not (sys.implementation.name == 'cpython' and (3,12,10) <= sys.version_info[:3] < (3,13) and sys.version_info.releaselevel == 'final' and sysconfig.get_platform() == 'win-amd64'))"`
  Pop $0
  Pop $1
  StrCmp $0 0 0 done
  StrCpy $PyExe "$PyRoot\python.exe"
  done:
FunctionEnd
Function FindPython
  StrCpy $PyExe ""
  StrCpy $PyRoot "$LOCALAPPDATA\Programs\Python\Python312"
  ReadRegStr $R7 HKCU "Software\Python\PythonCore\3.12\InstallPath" "ExecutablePath"
  StrCmp $R7 "$PyRoot\python.exe" 0 machine
  Call VerifyPython
  StrCmp $PyExe "" 0 done
  machine:
  StrCpy $PyRoot "$PROGRAMFILES64\Python312"
  ReadRegStr $R7 HKLM "Software\Python\PythonCore\3.12\InstallPath" "ExecutablePath"
  StrCmp $R7 "$PyRoot\python.exe" 0 done
  Call VerifyPython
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
  Call FindPython
  ${If} $PyExe == ""
    SetErrorLevel 59
    Abort
  ${EndIf}
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "prepare.py"
  !insertmacro CompleteMedia
  SetOutPath "$SYSDIR"
  nsExec::ExecToStack /TIMEOUT=400000 '"$PyExe" -I -S -B -X utf8 "$PLUGINSDIR\prepare.py" "${PIN}" "$INSTDIR" "${COMMIT}" --interactive-core-consent'
  Pop $0
  Pop $1
  ${If} $0 != "0"
    MessageBox MB_OK|MB_ICONSTOP "$(SetupError)" /SD IDOK
    SetErrorLevel 55
    Abort
  ${EndIf}
  ClearErrors
  SetOutPath "$SYSDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${PRODUCT}.lnk" "$PyExe" '-I -S -B -X utf8 "$INSTDIR\app\start.py" launcher' "$INSTDIR\app\xce.ico" 0
  CreateShortcut "$DESKTOP\${PRODUCT}.lnk" "$PyExe" '-I -S -B -X utf8 "$INSTDIR\app\start.py" launcher' "$INSTDIR\app\xce.ico" 0
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${PRODUCT} (Unsigned)"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\app\xce.ico,0"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "4.3.0-preview.5"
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
