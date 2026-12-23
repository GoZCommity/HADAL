; Builds Bluejay-Setup.exe:  ISCC /DVersion=1.0.0 installer.iss   (after pyinstaller bluejay.spec)
#ifndef Version
  #define Version "0.0.0"
#endif
#ifndef Dist
  #define Dist "dist\Bluejay"
#endif
[Setup]
AppId={{8E0B7C52-6F0E-4B1E-9C67-6B1D5C2A4F10}
AppName=Bluejay
AppVersion={#Version}
AppVerName=Bluejay {#Version}
AppPublisher=Bluejay
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Bluejay
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=Bluejay-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Bluejay.exe
UninstallDisplayName=Bluejay
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[Tasks]
Name: desktopicon; Description: "Put a shortcut on the desktop"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; what the first versions, called HADAL, left behind
Type: files; Name: "{app}\Hadal.exe"
Type: files; Name: "{autoprograms}\HADAL.lnk"
Type: files; Name: "{autodesktop}\HADAL.lnk"

[Registry]
; the "Open in Bluejay" entry is made in the app's settings; uninstalling removes it
Root: HKCU; Subkey: "Software\Classes\*\shell\Bluejay"; Flags: dontcreatekey uninsdeletekey

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Bluejay"; Filename: "{app}\Bluejay.exe"; AppUserModelID: "bluejay.toolbox"
Name: "{autodesktop}\Bluejay"; Filename: "{app}\Bluejay.exe"; AppUserModelID: "bluejay.toolbox"; Tasks: desktopicon
Name: "{autodesktop}\Bluejay"; Filename: "{app}\Bluejay.exe"; AppUserModelID: "bluejay.toolbox"; Check: HadOldIcon

[Run]
; Opened through Explorer: Windows stops anything Setup starts itself from following links, and winget installs FFmpeg as a link.
Filename: "{win}\explorer.exe"; Parameters: """{app}\Bluejay.exe"""; Description: "Open Bluejay"; Flags: nowait postinstall skipifsilent
Filename: "{win}\explorer.exe"; Parameters: """{app}\Bluejay.exe"""; Flags: nowait; Check: Relaunch

[Code]
var OldIcon: Boolean;
function HadOldIcon: Boolean;
begin
  Result := OldIcon and not WizardIsTaskSelected('desktopicon');
end;

function Relaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:relaunch|0}') = '1');
end;

{ Bluejay holds this mutex while it runs. An update waits for it to finish closing. }
function AppClosed(Quiet: Boolean): Boolean;
var I: Integer;
begin
  I := 0;
  while CheckForMutexes('Bluejay-single,HADAL-single') do begin
    if Quiet then begin
      I := I + 1;
      if I > 300 then begin Result := False; Exit; end;
      Sleep(250);
    end else if MsgBox('Bluejay is running. Close it, then click OK.', mbInformation, MB_OKCANCEL) = IDCANCEL then begin
      Result := False; Exit;
    end;
  end;
  Result := True;
end;

function InitializeSetup: Boolean;
begin
  OldIcon := FileExists(ExpandConstant('{autodesktop}\HADAL.lnk'));
  Result := AppClosed(WizardSilent);
end;

function InitializeUninstall: Boolean;
begin
  Result := AppClosed(UninstallSilent);
end;
