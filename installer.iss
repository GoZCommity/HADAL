; Builds HADAL-Setup.exe:  ISCC /DVersion=1.0.0 installer.iss   (after pyinstaller hadal.spec)
#ifndef Version
  #define Version "0.0.0"
#endif
#ifndef Dist
  #define Dist "dist\Hadal"
#endif
[Setup]
AppId={{8E0B7C52-6F0E-4B1E-9C67-6B1D5C2A4F10}
AppName=HADAL
AppVersion={#Version}
AppVerName=HADAL {#Version}
AppPublisher=HADAL
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\HADAL
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=HADAL-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Hadal.exe
UninstallDisplayName=HADAL
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[Tasks]
Name: desktopicon; Description: "Put a shortcut on the desktop"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\HADAL"; Filename: "{app}\Hadal.exe"; AppUserModelID: "hadal.toolbox"
Name: "{autodesktop}\HADAL"; Filename: "{app}\Hadal.exe"; AppUserModelID: "hadal.toolbox"; Tasks: desktopicon

[Run]
Filename: "{app}\Hadal.exe"; Description: "Open HADAL"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Hadal.exe"; Flags: nowait; Check: Relaunch

[Code]
function Relaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:relaunch|0}') = '1');
end;

{ HADAL holds this mutex while it runs. An update waits for it to finish closing. }
function HadalClosed(Quiet: Boolean): Boolean;
var I: Integer;
begin
  I := 0;
  while CheckForMutexes('HADAL-single') do begin
    if Quiet then begin
      I := I + 1;
      if I > 300 then begin Result := False; Exit; end;
      Sleep(250);
    end else if MsgBox('HADAL is running. Close it, then click OK.', mbInformation, MB_OKCANCEL) = IDCANCEL then begin
      Result := False; Exit;
    end;
  end;
  Result := True;
end;

function InitializeSetup: Boolean;
begin
  Result := HadalClosed(WizardSilent);
end;

function InitializeUninstall: Boolean;
begin
  Result := HadalClosed(UninstallSilent);
end;
