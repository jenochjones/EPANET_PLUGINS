; NSIS installer for EPANET 2.2 with Python plugin support (Windows x64).
;
; Build (from the repository root, after staging the install tree):
;   makensis -DSTAGE=/path/to/stage \
;     SRC_engines/packaging/windows/epanet-plugins.nsi
;
; The staging tree must contain:
;   bin\runepanet.exe, bin\epanet2.dll
;   python\python.exe ...        (embeddable Python, see README-windows.md)
;   share\epanet\python\epanet_plugins\...
;   share\epanet\examples\..., share\epanet\PYTHON_PLUGINS.md
;   include\*.h, lib\libepanet2.dll.a
;   LICENSE.txt / README files at the staging root (optional)

!ifndef STAGE
  !define STAGE "stage"
!endif
!ifndef VERSION
  !define VERSION "2.2.0"
!endif
!ifndef OUTFILE
  !define OUTFILE "EPANET-Plugins-${VERSION}-Windows-x64-Setup.exe"
!endif

Unicode True
Target amd64-unicode
Name "EPANET Plugins ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\EPANET Plugins"
InstallDirRegKey HKLM "Software\EPANET Plugins" "InstallDir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
BrandingText "EPANET 2.2 with Python plugins"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"

!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TEXT "EPANET with Python plugins is installed.$\r$\n$\r$\nTry it from a command prompt:$\r$\n  runepanet network.inp network.rpt --plugin my_plugin.py$\r$\n$\r$\nExample plugins and the authoring guide are in the Start Menu folder."
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

VIProductVersion "2.2.0.0"
VIAddVersionKey "ProductName" "EPANET Plugins"
VIAddVersionKey "FileDescription" "EPANET 2.2 with Python plugin support - installer"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "EPANET is MIT licensed; see LICENSE in the install folder."

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "This installer requires 64-bit Windows."
    Abort
  ${EndIf}
FunctionEnd

Section "EPANET with Python plugins (required)" SecCore
  SectionIn RO
  SetOutPath "$INSTDIR\bin"
  File "${STAGE}\bin\runepanet.exe"
  File "${STAGE}\bin\epanet2.dll"

  ; Bundled embeddable Python: plugins run without a system Python install.
  SetOutPath "$INSTDIR\python"
  File /r "${STAGE}\python\*.*"

  SetOutPath "$INSTDIR\share\epanet\python\epanet_plugins"
  File /r "${STAGE}\share\epanet\python\epanet_plugins\*.*"
  SetOutPath "$INSTDIR\share\epanet"
  File "${STAGE}\share\epanet\PYTHON_PLUGINS.md"

  SetOutPath "$INSTDIR"
  File /nonfatal "${STAGE}\LICENSE.txt"
  File /nonfatal "${STAGE}\README.md"

  WriteRegStr HKLM "Software\EPANET Plugins" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EPANET Plugins" \
      "DisplayName" "EPANET Plugins ${VERSION}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EPANET Plugins" \
      "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EPANET Plugins" \
      "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EPANET Plugins" \
      "Publisher" "EPANET Plugins"
  WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EPANET Plugins" \
      "NoModify" 1
  WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EPANET Plugins" \
      "NoRepair" 1
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\EPANET Plugins"
  CreateShortcut "$SMPROGRAMS\EPANET Plugins\Plugin authoring guide.lnk" \
      "$INSTDIR\share\epanet\PYTHON_PLUGINS.md"
  CreateShortcut "$SMPROGRAMS\EPANET Plugins\Uninstall EPANET Plugins.lnk" \
      "$INSTDIR\Uninstall.exe"
SectionEnd

Section "Example plugins and tutorial network" SecExamples
  SetOutPath "$INSTDIR\share\epanet\examples"
  File /r "${STAGE}\share\epanet\examples\*.*"
  CreateShortcut "$SMPROGRAMS\EPANET Plugins\Example plugins.lnk" \
      "$INSTDIR\share\epanet\examples"
SectionEnd

Section "Toolkit headers and import library" SecDev
  SetOutPath "$INSTDIR\include"
  File "${STAGE}\include\*.h"
  SetOutPath "$INSTDIR\lib"
  File /nonfatal "${STAGE}\lib\*.a"
  File /nonfatal "${STAGE}\lib\*.lib"
SectionEnd

Section "Add runepanet to the system PATH" SecPath
  ReadRegStr $0 HKLM "SYSTEM\CurrentControlSet\Control\Session Manager\Environment" "Path"
  ${If} $0 == ""
    WriteRegExpandStr HKLM "SYSTEM\CurrentControlSet\Control\Session Manager\Environment" \
        "Path" "$INSTDIR\bin"
  ${Else}
    ; Append only if not already present (simple substring check).
    Push $0
    Push "$INSTDIR\bin"
    Call StrContains
    Pop $1
    ${If} $1 == ""
      WriteRegExpandStr HKLM "SYSTEM\CurrentControlSet\Control\Session Manager\Environment" \
          "Path" "$0;$INSTDIR\bin"
    ${EndIf}
  ${EndIf}
  SendMessage ${HWND_BROADCAST} ${WM_SETTINGCHANGE} 0 "STR:Environment" /TIMEOUT=5000
SectionEnd

; StrContains: stack = haystack, needle -> result (needle or "")
Function StrContains
  Exch $R1 ; needle
  Exch
  Exch $R2 ; haystack
  Push $R3
  Push $R4
  Push $R5
  StrLen $R3 $R1
  StrCpy $R4 0
  loop:
    StrCpy $R5 $R2 $R3 $R4
    StrCmp $R5 $R1 found
    StrCmp $R5 "" notfound
    IntOp $R4 $R4 + 1
    Goto loop
  found:
    StrCpy $R1 $R1
    Goto done
  notfound:
    StrCpy $R1 ""
  done:
    Pop $R5
    Pop $R4
    Pop $R3
    Pop $R2
    Exch $R1
FunctionEnd

LangString DESC_SecCore ${LANG_ENGLISH} \
  "runepanet, the EPANET toolkit DLL, the Python plugin host, and a bundled Python runtime."
LangString DESC_SecExamples ${LANG_ENGLISH} \
  "Example plugins (pressure watch, CSV logger, pump control) and the tutorial network."
LangString DESC_SecDev ${LANG_ENGLISH} \
  "C toolkit headers and the import library for building against epanet2.dll."
LangString DESC_SecPath ${LANG_ENGLISH} \
  "Adds the install bin folder to the system PATH so runepanet works from any prompt."

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} $(DESC_SecCore)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecExamples} $(DESC_SecExamples)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDev} $(DESC_SecDev)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecPath} $(DESC_SecPath)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  RMDir /r "$INSTDIR\bin"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\share"
  RMDir /r "$INSTDIR\include"
  RMDir /r "$INSTDIR\lib"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  RMDir /r "$SMPROGRAMS\EPANET Plugins"
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EPANET Plugins"
  DeleteRegKey HKLM "Software\EPANET Plugins"
  ; Note: the PATH entry is left in place; removing it safely needs
  ; string surgery on a shared system value. It is harmless if the
  ; folder is gone, and the user can remove it in Environment Variables.
SectionEnd
