; Builds Tanto-Setup.exe:  ISCC /DVersion=1.0.0 installer.iss   (after pyinstaller tanto.spec)
#ifndef Version
  #define Version "0.0.0"
#endif
#ifndef Dist
  #define Dist "dist\Tanto"
#endif
[Setup]
AppId={{8E0B7C52-6F0E-4B1E-9C67-6B1D5C2A4F10}
AppName=Tanto
AppVersion={#Version}
AppVerName=Tanto {#Version}
AppPublisher=Tanto
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Tanto
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=Tanto-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Tanto.exe
UninstallDisplayName=Tanto
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; what versions with the earlier names, HADAL and Bluejay, left behind
Type: files; Name: "{app}\Hadal.exe"
Type: files; Name: "{autoprograms}\HADAL.lnk"
Type: files; Name: "{autodesktop}\HADAL.lnk"
Type: files; Name: "{app}\Bluejay.exe"
Type: files; Name: "{autoprograms}\Bluejay.lnk"
Type: files; Name: "{autodesktop}\Bluejay.lnk"

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\Tanto models"
Type: filesandordirs; Name: "{localappdata}\Tanto ffmpeg"

[Registry]
; the "Open in Tanto" entry is made in the app's settings; uninstalling removes it
Root: HKCU; Subkey: "Software\Classes\*\shell\Tanto"; Flags: dontcreatekey uninsdeletekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Tanto"; Flags: dontcreatekey uninsdeletevalue

; someone who had "Open in Bluejay" keeps it under the new name
Root: HKCU; Subkey: "Software\Classes\*\shell\Tanto"; ValueType: string; ValueData: "Open in Tanto"; Check: HadMenu
Root: HKCU; Subkey: "Software\Classes\*\shell\Tanto"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\Tanto.exe"; Check: HadMenu
Root: HKCU; Subkey: "Software\Classes\*\shell\Tanto\command"; ValueType: string; ValueData: """{app}\Tanto.exe"" ""%1"""; Check: HadMenu
Root: HKCU; Subkey: "Software\Classes\*\shell\Bluejay"; Flags: dontcreatekey deletekey

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Tanto"; Filename: "{app}\Tanto.exe"; AppUserModelID: "tanto.toolbox"
Name: "{autodesktop}\Tanto"; Filename: "{app}\Tanto.exe"; AppUserModelID: "tanto.toolbox"; Check: WantIcon

[Run]
; Opened through Explorer: Windows stops anything Setup starts itself from following links, and winget installs FFmpeg as a link.
Filename: "{win}\explorer.exe"; Parameters: """{app}\Tanto.exe"""; Description: "Open Tanto"; Flags: nowait postinstall skipifsilent
Filename: "{win}\explorer.exe"; Parameters: """{app}\Tanto.exe"""; Flags: nowait; Check: Relaunch

[Code]
var OldIcon, OldMenu, NewHere: Boolean;
function HadMenu: Boolean;
begin
  Result := OldMenu;
end;

{ A first install always gets a desktop shortcut. An update keeps it, but doesn't bring back one that was deleted. }
function WantIcon: Boolean;
begin
  Result := NewHere or OldIcon;
end;

function Relaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:relaunch|0}') = '1');
end;

{ Tanto holds this mutex while it runs. An update waits for it to finish closing. }
function AppClosed(Quiet: Boolean): Boolean;
var I: Integer;
begin
  I := 0;
  while CheckForMutexes('Tanto-single,Bluejay-single,HADAL-single') do begin
    if Quiet then begin
      I := I + 1;
      if I > 300 then begin Result := False; Exit; end;
      Sleep(250);
    end else if MsgBox('Tanto is running. Close it, then click OK.', mbInformation, MB_OKCANCEL) = IDCANCEL then begin
      Result := False; Exit;
    end;
  end;
  Result := True;
end;

function InitializeSetup: Boolean;
begin
  OldIcon := FileExists(ExpandConstant('{autodesktop}\HADAL.lnk')) or FileExists(ExpandConstant('{autodesktop}\Bluejay.lnk')) or FileExists(ExpandConstant('{autodesktop}\Tanto.lnk'));
  NewHere := not RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E0B7C52-6F0E-4B1E-9C67-6B1D5C2A4F10}_is1');
  OldMenu := RegKeyExists(HKCU, 'Software\Classes\*\shell\Bluejay');
  Result := AppClosed(WizardSilent);
end;

function InitializeUninstall: Boolean;
begin
  Result := AppClosed(UninstallSilent);
end;
