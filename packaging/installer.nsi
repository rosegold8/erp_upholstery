; Instalador de Tapicerías Perales (NSIS 3, licencia zlib). Se compila con packaging\build_installer.ps1
;
; Instalación normal: asistente en español con carpeta, datos de conexión a MariaDB y accesos directos.
; Instalación silenciada (varios PCs):
;   TapiceriaERP-Setup-1.0.0.exe /S /HOST=192.168.1.10 /PORT=3306 /DBNAME=tapiceria /DBUSER=tapiceria /DBPASS=clave [/SERVER=1] [/D=C:\Ruta]
;   (/SERVER=1 activa las copias de seguridad automáticas; en los puestos no se pone. /D= debe ir el último)
; Una actualización NO toca config\app.ini ni la carpeta backups.

Unicode true
SetCompressor /SOLID lzma
ManifestDPIAware true

!ifndef VERSION
  !define VERSION "1.0.0"
!endif
!ifndef SRC
  !define SRC "..\dist\TapiceriaERP"
!endif
!ifndef OUTFILE
  !define OUTFILE "..\dist\TapiceriaERP-Setup-${VERSION}.exe"
!endif
!ifndef ICON
  !define ICON "tapiceria.ico"
!endif

!define APPNAME "Tapicerías Perales"
!define OLDNAME "Tapicería ERP"   ; nombre hasta la 1.0.0: al actualizar se quitan sus accesos directos
; Los nombres técnicos siguientes no cambian: así una actualización encuentra la instalación anterior.
!define APPDIR "Tapiceria ERP"
!define EXE "TapiceriaERP.exe"
!define ADMINEXE "TapiceriaERP-Admin.exe"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\TapiceriaERP"

; TEST_USER genera una variante sin permisos de administrador (HKCU y carpeta del usuario)
; solo para probar el instalador de forma automática. El instalador real exige administrador.
!ifdef TEST_USER
  RequestExecutionLevel user
  !define ROOT HKCU
  InstallDir "$LOCALAPPDATA\${APPDIR}"
!else
  RequestExecutionLevel admin
  !define ROOT HKLM
  InstallDir "$PROGRAMFILES64\${APPDIR}"
!endif
InstallDirRegKey ${ROOT} "${UNINST_KEY}" "InstallLocation"

Name "${APPNAME}"
OutFile "${OUTFILE}"
BrandingText "${APPNAME} ${VERSION}"

!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

!insertmacro GetParameters
!insertmacro GetOptions
!insertmacro GetSize

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Este asistente instalará ${APPNAME} ${VERSION} en su equipo.$\r$\n$\r$\nNecesita un servidor MariaDB en la red (lo instala y configura el administrador). Si ya había una versión instalada se actualizará conservando su configuración y sus copias de seguridad.$\r$\n$\r$\nCierre ${APPNAME} antes de continuar."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_FINISHPAGE_RUN_TEXT "Abrir ${APPNAME} ahora"

Var Dialog
Var hHost
Var hPort
Var hDb
Var hUser
Var hPass
Var hServer
Var vHost
Var vPort
Var vDb
Var vUser
Var vPass
Var vServer

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
Page custom ConfigPageCreate ConfigPageLeave
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Spanish"

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=3082 "ProductName" "${APPNAME}"
VIAddVersionKey /LANG=3082 "FileDescription" "Instalador de ${APPNAME}"
VIAddVersionKey /LANG=3082 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=3082 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=3082 "LegalCopyright" "Software libre: ver la carpeta licenses"

; ----------------------------------------------------------------- inicio
Function LaunchApp
  ; explorer.exe abre el programa SIN privilegios de administrador (el instalador sí los tiene)
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\${EXE}"'
FunctionEnd

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "${APPNAME} requiere Windows de 64 bits."
    Abort
  ${EndIf}
  SetRegView 64
  StrCpy $vHost "127.0.0.1"
  StrCpy $vPort "3306"
  StrCpy $vDb "tapiceria"
  StrCpy $vUser "tapiceria"
  StrCpy $vPass ""
  StrCpy $vServer "0"

  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/HOST=" $R1
  ${IfNot} ${Errors}
    StrCpy $vHost $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/PORT=" $R1
  ${IfNot} ${Errors}
    StrCpy $vPort $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/DBNAME=" $R1
  ${IfNot} ${Errors}
    StrCpy $vDb $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/DBUSER=" $R1
  ${IfNot} ${Errors}
    StrCpy $vUser $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/DBPASS=" $R1
  ${IfNot} ${Errors}
    StrCpy $vPass $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/SERVER=" $R1
  ${IfNot} ${Errors}
    StrCpy $vServer $R1
  ${EndIf}
  ClearErrors
FunctionEnd

; ------------------------------------------------- página de conexión a MariaDB
Function ConfigPageCreate
  ; En una actualización ya existe la configuración: se conserva y se omite la página.
  ${If} ${FileExists} "$INSTDIR\config\app.ini"
    Abort
  ${EndIf}
  !insertmacro MUI_HEADER_TEXT "Conexión con la base de datos" "Datos del servidor MariaDB (los facilita quien lo administra)."
  nsDialogs::Create 1018
  Pop $Dialog
  ${If} $Dialog == error
    Abort
  ${EndIf}

  ${NSD_CreateLabel} 0 4u 60u 10u "Servidor (IP o nombre):"
  Pop $0
  ${NSD_CreateText} 64u 2u 110u 12u "$vHost"
  Pop $hHost
  ${NSD_CreateLabel} 0 22u 60u 10u "Puerto:"
  Pop $0
  ${NSD_CreateText} 64u 20u 40u 12u "$vPort"
  Pop $hPort
  ${NSD_CreateLabel} 0 40u 60u 10u "Base de datos:"
  Pop $0
  ${NSD_CreateText} 64u 38u 110u 12u "$vDb"
  Pop $hDb
  ${NSD_CreateLabel} 0 58u 60u 10u "Usuario:"
  Pop $0
  ${NSD_CreateText} 64u 56u 110u 12u "$vUser"
  Pop $hUser
  ${NSD_CreateLabel} 0 76u 60u 10u "Contraseña:"
  Pop $0
  ${NSD_CreatePassword} 64u 74u 110u 12u "$vPass"
  Pop $hPass
  ${NSD_CreateCheckbox} 0 98u 100% 12u "Este PC es el servidor: activar las copias de seguridad automáticas"
  Pop $hServer
  ${If} $vServer == "1"
    ${NSD_Check} $hServer
  ${EndIf}
  ${NSD_CreateLabel} 0 114u 100% 24u "Déjelo sin marcar en los puestos de trabajo. La contraseña se guarda en config\app.ini, que solo puede modificar un administrador del equipo."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function ConfigPageLeave
  ${NSD_GetText} $hHost $vHost
  ${NSD_GetText} $hPort $vPort
  ${NSD_GetText} $hDb $vDb
  ${NSD_GetText} $hUser $vUser
  ${NSD_GetText} $hPass $vPass
  ${NSD_GetState} $hServer $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $vServer "1"
  ${Else}
    StrCpy $vServer "0"
  ${EndIf}

  ${If} $vHost == ""
    MessageBox MB_ICONEXCLAMATION "Indique el servidor."
    Abort
  ${EndIf}
  IntOp $0 $vPort + 0
  ${If} $0 < 1
  ${OrIf} $0 > 65535
    MessageBox MB_ICONEXCLAMATION "El puerto debe ser un número entre 1 y 65535."
    Abort
  ${EndIf}
  ${If} $vDb == ""
  ${OrIf} $vUser == ""
    MessageBox MB_ICONEXCLAMATION "Indique la base de datos y el usuario."
    Abort
  ${EndIf}
  ${If} $vPass == ""
    MessageBox MB_ICONEXCLAMATION "Indique la contraseña del usuario de la base de datos."
    Abort
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------- instalación
Section "${APPNAME} (obligatorio)" SecApp
  SectionIn RO
  !ifdef TEST_USER
    SetShellVarContext current
  !else
    SetShellVarContext all
  !endif

  ; Instalación silenciosa sin configuración previa: la contraseña es obligatoria.
  ${IfNot} ${FileExists} "$INSTDIR\config\app.ini"
    ${If} ${Silent}
    ${AndIf} $vPass == ""
      SetErrorLevel 3
      Abort "Falta /DBPASS= para crear la configuración."
    ${EndIf}
  ${EndIf}

  SetOutPath "$INSTDIR"
  ; app.ini nunca se empaqueta (llevaría una contraseña): se crea aquí o se conserva el existente.
  File /r /x "app.ini" "${SRC}\*.*"

  ${IfNot} ${FileExists} "$INSTDIR\config\app.ini"
    CreateDirectory "$INSTDIR\config"
    WriteINIStr "$INSTDIR\config\app.ini" "database" "host" "$vHost"
    WriteINIStr "$INSTDIR\config\app.ini" "database" "port" "$vPort"
    WriteINIStr "$INSTDIR\config\app.ini" "database" "name" "$vDb"
    WriteINIStr "$INSTDIR\config\app.ini" "database" "user" "$vUser"
    WriteINIStr "$INSTDIR\config\app.ini" "database" "password" "$vPass"
    WriteINIStr "$INSTDIR\config\app.ini" "backup" "folder" "backups"
    WriteINIStr "$INSTDIR\config\app.ini" "backup" "keep" "14"
    ${If} $vServer == "1"
      WriteINIStr "$INSTDIR\config\app.ini" "backup" "auto_hours" "24"
    ${Else}
      WriteINIStr "$INSTDIR\config\app.ini" "backup" "auto_hours" "0"
    ${EndIf}
  ${EndIf}

  ; Carpeta de copias: los usuarios del equipo deben poder escribir en ella
  ; (S-1-5-32-545 = grupo «Usuarios», válido en cualquier idioma de Windows).
  CreateDirectory "$INSTDIR\backups"
  nsExec::Exec 'icacls "$INSTDIR\backups" /grant *S-1-5-32-545:(OI)(CI)M'
  Pop $0

  WriteUninstaller "$INSTDIR\uninstall.exe"

  Delete "$SMPROGRAMS\${OLDNAME}\*.lnk"
  RMDir "$SMPROGRAMS\${OLDNAME}"
  Delete "$DESKTOP\${OLDNAME}.lnk"
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\${EXE}" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Comprobar la instalación.lnk" "$SYSDIR\cmd.exe" '/k ""$INSTDIR\${ADMINEXE}" check"' "$INSTDIR\${EXE}" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Carpeta de copias de seguridad.lnk" "$INSTDIR\backups"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Desinstalar ${APPNAME}.lnk" "$INSTDIR\uninstall.exe"

  ; Entrada en «Aplicaciones instaladas» / «Agregar o quitar programas»
  WriteRegStr ${ROOT} "${UNINST_KEY}" "DisplayName" "${APPNAME}"
  WriteRegStr ${ROOT} "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr ${ROOT} "${UNINST_KEY}" "Publisher" "${APPNAME}"
  WriteRegStr ${ROOT} "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr ${ROOT} "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr ${ROOT} "${UNINST_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr ${ROOT} "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD ${ROOT} "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD ${ROOT} "${UNINST_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD ${ROOT} "${UNINST_KEY}" "EstimatedSize" "$0"
SectionEnd

Section "Acceso directo en el escritorio" SecDesktop
  !ifdef TEST_USER
    SetShellVarContext current
  !else
    SetShellVarContext all
  !endif
  SetOutPath "$INSTDIR"
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\${EXE}" 0
SectionEnd

LangString DESC_SecApp ${LANG_SPANISH} "Programa, herramienta de administración, documentación y licencias."
LangString DESC_SecDesktop ${LANG_SPANISH} "Crea un acceso directo a ${APPNAME} en el escritorio."
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecApp} $(DESC_SecApp)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} $(DESC_SecDesktop)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

; ----------------------------------------------------------- desinstalación
Function un.onInit
  SetRegView 64
FunctionEnd

Section "Uninstall"
  !ifdef TEST_USER
    SetShellVarContext current
  !else
    SetShellVarContext all
  !endif

  ; Solo se borra lo que instaló el programa. NUNCA se hace RMDir /r de $INSTDIR entero.
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\${ADMINEXE}"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\config\app.example.ini"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\db"
  RMDir /r "$INSTDIR\docs"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\uninstall.exe"

  Delete "$SMPROGRAMS\${APPNAME}\*.lnk"
  RMDir "$SMPROGRAMS\${APPNAME}"
  Delete "$DESKTOP\${APPNAME}.lnk"
  DeleteRegKey ${ROOT} "${UNINST_KEY}"

  ; Datos del usuario: se conservan (RMDir sin /r solo borra carpetas vacías).
  RMDir "$INSTDIR\config"
  RMDir "$INSTDIR\backups"
  RMDir "$INSTDIR"

  ${If} ${FileExists} "$INSTDIR\config\app.ini"
  ${OrIf} ${FileExists} "$INSTDIR\backups"
    MessageBox MB_ICONINFORMATION|MB_OK "${APPNAME} se ha desinstalado.$\r$\n$\r$\nSe han conservado sus datos en:$\r$\n$INSTDIR$\r$\n(config\app.ini y la carpeta backups). Bórrelos a mano si ya no los necesita." /SD IDOK
  ${EndIf}
SectionEnd
