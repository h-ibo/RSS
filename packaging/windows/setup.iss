; Inno Setup recipe. CI passes the version: iscc /DVersion=0.1.0 packaging\windows\setup.iss
; It expects dist\HaberOzetleyici and build\MicrosoftEdgeWebview2Setup.exe.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6E0B6E5B-6C2D-4B0E-9B43-0C2D1E8A5F17}
AppName=Haber Özetleyici
AppVersion={#Version}
AppPublisher=Haber Özetleyici contributors
VersionInfoVersion={#Version}
DefaultDirName={autopf}\HaberOzetleyici
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile=..\..\LICENSE
OutputDir=..\..\dist
OutputBaseFilename=HaberOzetleyici-{#Version}-windows-x64
UninstallDisplayIcon={app}\HaberOzetleyici.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "..\..\dist\HaberOzetleyici\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\..\build\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2

[Icons]
Name: "{autoprograms}\Haber Özetleyici"; Filename: "{app}\HaberOzetleyici.exe"
Name: "{autodesktop}\Haber Özetleyici"; Filename: "{app}\HaberOzetleyici.exe"; Tasks: desktopicon

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; Check: NeedsWebView2
Filename: "{app}\HaberOzetleyici.exe"; Description: "{cm:LaunchProgram,Haber Özetleyici}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\HaberOzetleyici.exe"; Flags: nowait; Check: IsUpdate

[Code]
const
  WebView2 = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

// The app updates itself by starting this installer with /WAITPID=<its process id> and quitting.
function OpenProcess(Access: Cardinal; Inherit: Boolean; Pid: Cardinal): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: Cardinal): Cardinal;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:WAITPID|}') <> '';
end;

function InitializeSetup: Boolean;
var
  Process: THandle;
begin
  if IsUpdate then
  begin
    Process := OpenProcess($00100000 { SYNCHRONIZE }, False, StrToIntDef(ExpandConstant('{param:WAITPID|0}'), 0));
    if Process <> 0 then
    begin
      WaitForSingleObject(Process, 20000);
      CloseHandle(Process);
    end;
  end;
  Result := True;
end;

function HasVersion(Root: Integer; Key: String): Boolean;
var
  Found: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', Found) and (Found <> '') and (Found <> '0.0.0.0');
end;

function NeedsWebView2: Boolean;
begin
  Result := not (HasVersion(HKLM, 'SOFTWARE\WOW6432Node\' + WebView2)
    or HasVersion(HKLM, 'SOFTWARE\' + WebView2)
    or HasVersion(HKCU, 'Software\' + WebView2));
end;
