; Inno Setup script for the PAC ACARS installer (https://jrsoftware.org/isinfo.php)
; Built by build_acars.bat after PyInstaller has produced dist\PAC ACARS\

; build_acars.bat passes these for the PRA edition (build_acars.bat pra); on its own this builds PAC ACARS.
#ifndef AppName
  #define AppName "PAC ACARS"
#endif
#define AppVersion "1.4.0.1"
#ifndef Publisher
  #define Publisher "Pagani Air Cargo"
#endif
#ifndef AppIdValue
  #define AppIdValue "{{0945C192-A719-4B31-A88D-929DE0688128}"
#endif
#ifndef FileBase
  #define FileBase "PAC-ACARS"
#endif
#ifndef AppIcon
  #define AppIcon "pac-acars.ico"
#endif
#ifndef Scheme
  #define Scheme "pacacars"
#endif

[Setup]
AppId={#AppIdValue}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#Publisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename={#FileBase}-Setup-{#AppVersion}
SetupIconFile=..\assets\{#AppIcon}
UninstallDisplayIcon={app}\{#AppName}.exe
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppName}.exe"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppName}.exe"; Tasks: desktopicon

[Registry]
; pacacars:// links from the PAC website open PAC ACARS with the flight loaded
Root: HKCU; Subkey: "Software\Classes\{#Scheme}"; ValueType: string; ValueName: ""; ValueData: "URL:{#AppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\{#Scheme}"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\{#Scheme}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppName}.exe"",0"
Root: HKCU; Subkey: "Software\Classes\{#Scheme}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppName}.exe"" ""%1"""

[Run]
Filename: "{app}\{#AppName}.exe"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent
; in-app updates install silently: start the new version when it's done
Filename: "{app}\{#AppName}.exe"; Flags: nowait skipifnotsilent

[UninstallDelete]
; settings and logs in %APPDATA%\PAC ACARS are kept, so a reinstall remembers your setup

[Code]
// In-app updates start this installer silently and PAC ACARS closes a second later. Make sure it has really
// closed (its files can't be replaced while it runs), then give Windows a moment to release them.
// No /T: the installer itself was started by PAC ACARS, and /T would close the installer too.
function InitializeSetup(): Boolean;
var
  Code: Integer;
begin
  if WizardSilent() then
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM "{#AppName}.exe"', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1500);
  end;
  Result := True;
end;
