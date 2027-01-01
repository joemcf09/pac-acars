; Inno Setup script for the PAC ACARS installer (https://jrsoftware.org/isinfo.php)
; Built by build_acars.bat after PyInstaller has produced dist\PAC ACARS\

; build_acars.bat passes these for the PRA edition (build_acars.bat pra); on its own this builds PAC ACARS.
#ifndef AppName
  #define AppName "PAC ACARS"
#endif
#define AppVersion "1.4.6.2"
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
; 1.4.2: the X-Plane banner reads the PAC company printer, which only the PAC edition has
#if Scheme == "pacacars"
  #define XPBanner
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
#ifdef XPBanner
Name: "xpbanner"; Description: "Show important PAC messages (loadsheet, stand changes, reroutes) as a banner in X-Plane, with a chime. Adds a small FlyWithLua script."; GroupDescription: "X-Plane (FlyWithLua found):"; Check: XPFound
#endif

[Files]
Source: "dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef XPBanner
; a copy is always kept with the app for installing by hand (see the How to install file in that folder)
Source: "..\xplane\*"; DestDir: "{app}\X-Plane banner"; Flags: ignoreversion
#endif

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

#ifdef XPBanner
// 1.4.2: the X-Plane banner. X-Plane lists where it is installed in x-plane_install_12.txt / _11.txt in the user's
// local app data, one folder per line. Offered when FlyWithLua's Scripts folder is found in one of them; a silent
// in-app update only refreshes the script where the pilot installed it before, it never adds it.
var
  XPDirs: TStringList;

procedure FindXPlane(ListName: String);
var
  Lines: TArrayOfString;
  I: Integer;
  D: String;
begin
  if not LoadStringsFromFile(ExpandConstant('{localappdata}\') + ListName, Lines) then exit;
  for I := 0 to GetArrayLength(Lines) - 1 do
  begin
    D := RemoveBackslashUnlessRoot(Trim(Lines[I]));
    if (D <> '') and DirExists(D + '\Resources\plugins\FlyWithLua\Scripts') then
      if XPDirs.IndexOf(D + '\Resources\plugins\FlyWithLua\Scripts') < 0 then
        XPDirs.Add(D + '\Resources\plugins\FlyWithLua\Scripts');
  end;
end;

function XPFound(): Boolean;
begin
  if XPDirs = nil then
  begin
    XPDirs := TStringList.Create;
    FindXPlane('x-plane_install_12.txt');
    FindXPlane('x-plane_install_11.txt');
  end;
  Result := XPDirs.Count > 0;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  I: Integer;
  Src, D: String;
begin
  if (CurStep <> ssPostInstall) or not XPFound() then exit;
  Src := ExpandConstant('{app}\X-Plane banner\');
  for I := 0 to XPDirs.Count - 1 do
  begin
    D := XPDirs[I] + '\';
    if (WizardSilent() and FileExists(D + 'PAC_ACARS_Banner.lua')) or ((not WizardSilent()) and WizardIsTaskSelected('xpbanner')) then
    begin
      FileCopy(Src + 'PAC_ACARS_Banner.lua', D + 'PAC_ACARS_Banner.lua', False);
      FileCopy(Src + 'pac_chime.wav', D + 'pac_chime.wav', False);
    end;
  end;
end;
#endif
