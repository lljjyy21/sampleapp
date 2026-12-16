; 投标助手 Windows 安装包。在 Linux 或 Windows 上用 makensis 生成，见 build_windows.sh。
Unicode true
!include "MUI2.nsh"
!define NAME "投标助手"
!define DIR "ProgenBid"
!define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIR}"
Name "PROGEN ${NAME} ${VERSION}"
OutFile "${OUT}"
InstallDir "$PROGRAMFILES64\${DIR}"
InstallDirRegKey HKLM "${UNINST}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\启动投标助手.bat"
!define MUI_FINISHPAGE_RUN_TEXT "现在启动投标助手"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Section "投标助手（必选）" SecMain
  SectionIn RO
  SetShellVarContext all
  ; 升级时先清掉旧程序文件，设置和四个库不在这里，不受影响
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\服务端"
  RMDir /r "$INSTDIR\网页"
  RMDir /r "$INSTDIR\VI规范"
  RMDir /r "$INSTDIR\tesseract"
  SetOutPath "$INSTDIR"
  File /r "${STAGE}/*"
  ; 设置和搜索索引放在 ProgramData，普通用户也能写
  CreateDirectory "$APPDATA\${DIR}"
  nsExec::Exec 'icacls "$APPDATA\${DIR}" /grant *S-1-5-32-545:(OI)(CI)M /T'
  CreateDirectory "$SMPROGRAMS\${NAME}"
  CreateShortcut "$SMPROGRAMS\${NAME}\${NAME}.lnk" "$INSTDIR\启动投标助手.bat" "" "$INSTDIR\runtime\python.exe"
  CreateShortcut "$SMPROGRAMS\${NAME}\一键统一格式（把文件拖上来）.lnk" "$INSTDIR\一键统一格式.bat" "" "$INSTDIR\runtime\python.exe"
  CreateShortcut "$SMPROGRAMS\${NAME}\安装与使用说明.lnk" "$INSTDIR\安装与使用说明.txt"
  CreateShortcut "$SMPROGRAMS\${NAME}\卸载.lnk" "$INSTDIR\uninstall.exe"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKLM "${UNINST}" "DisplayName" "PROGEN ${NAME}"
  WriteRegStr HKLM "${UNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${UNINST}" "Publisher" "宁波培罗成集团有限公司"
  WriteRegStr HKLM "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINST}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKLM "${UNINST}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINST}" "NoRepair" 1
SectionEnd

Section "桌面快捷方式" SecDesk
  SetShellVarContext all
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\启动投标助手.bat" "" "$INSTDIR\runtime\python.exe"
  CreateShortcut "$DESKTOP\一键统一格式（把文件拖上来）.lnk" "$INSTDIR\一键统一格式.bat" "" "$INSTDIR\runtime\python.exe"
SectionEnd

Section "允许局域网里的其他电脑访问（添加防火墙规则）" SecFw
  nsExec::Exec 'netsh advfirewall firewall delete rule name="PROGEN Bid Assistant"'
  nsExec::Exec 'netsh advfirewall firewall add rule name="PROGEN Bid Assistant" dir=in action=allow program="$INSTDIR\runtime\python.exe" enable=yes profile=private,domain'
SectionEnd

Section /o "开机登录后自动启动" SecAuto
  SetShellVarContext all
  CreateShortcut "$SMSTARTUP\${NAME}.lnk" "$INSTDIR\启动投标助手.bat" "--no-browser" "$INSTDIR\runtime\python.exe" 0 SW_SHOWMINIMIZED
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} "程序本身，自带运行环境和扫描件文字识别（Tesseract），不需要另外安装 Python。"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesk} "在桌面放“投标助手”和“一键统一格式”两个图标。"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecFw} "这台电脑当主机时需要。只对专用网络和域网络开放，公用网络不开放。"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAuto} "主机每次开机登录后自动运行投标助手，窗口最小化。"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  SetShellVarContext all
  nsExec::Exec 'netsh advfirewall firewall delete rule name="PROGEN Bid Assistant"'
  Delete "$DESKTOP\${NAME}.lnk"
  Delete "$DESKTOP\一键统一格式（把文件拖上来）.lnk"
  Delete "$SMSTARTUP\${NAME}.lnk"
  RMDir /r "$SMPROGRAMS\${NAME}"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKLM "${UNINST}"
  ; 设置（ProgramData\ProgenBid）和资料库、模板库、图片库、项目库一律保留，不删除
SectionEnd
