; The installer (Inno Setup 6): run by tools/release.py, which passes
; Version, Source (dist\Reliquary), Out (the folder) and Art (its pictures).
; For this user only, no administrator rights asked. The vaults are in
; %LOCALAPPDATA%\Reliquary: neither an update nor the removal touches them.

[Setup]
AppId={{7B0E6C52-4C0F-4E0B-9C43-5D2C5A0E8F31}
AppName=Reliquary
AppVersion={#Version}
AppVerName=Reliquary {#Version}
AppPublisher=Nari-x
AppPublisherURL=https://github.com/Nari-x/reliquary
VersionInfoVersion={#Version}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DefaultDirName={autopf}\Reliquary
DisableProgramGroupPage=yes
; reliquary/instance.py: a running Reliquary has to be closed first (it may
; be in the middle of a download)
AppMutex=Reliquary.exe is running
CloseApplications=no
OutputDir={#Out}
OutputBaseFilename=Reliquary-{#Version}-setup
SetupIconFile=..\reliquary.ico
UninstallDisplayIcon={app}\Reliquary.exe
UninstallDisplayName=Reliquary
WizardStyle=modern
WizardImageFile={#Art}\side.bmp
WizardSmallImageFile={#Art}\corner.bmp
Compression=lzma2/max
SolidCompression=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[CustomMessages]
en.VaultsStay=Reliquary is removed. Your vaults are still here:%n%n%1%n%nIf you don't need them any more, delete this folder yourself.
ru.VaultsStay=Reliquary удалён. Твои сейфы остались здесь:%n%n%1%n%nЕсли они больше не нужны, удали эту папку вручную.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; the old version's own files, so none of them mix with the new ones
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Reliquary"; Filename: "{app}\Reliquary.exe"; AppUserModelID: "Reliquary.App"
Name: "{autodesktop}\Reliquary"; Filename: "{app}\Reliquary.exe"; AppUserModelID: "Reliquary.App"; Tasks: desktopicon

[Run]
Filename: "{app}\Reliquary.exe"; Description: "{cm:LaunchProgram,Reliquary}"; Flags: nowait postinstall skipifsilent

; after «Обновить» in the program itself
Filename: "{app}\Reliquary.exe"; Flags: nowait; Check: Updating

[Code]
function Updating: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

// «Обновить»: the program that started this is just closing
function InitializeSetup: Boolean;
var
  I: Integer;
begin
  if Updating then
    for I := 1 to 600 do
    begin
      if not CheckForMutexes('Reliquary.exe is running') then
        Break;
      Sleep(200);
    end;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Vaults: String;
begin
  Vaults := ExpandConstant('{localappdata}\Reliquary');
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent
     and DirExists(Vaults) then
    MsgBox(FmtMessage(CustomMessage('VaultsStay'), [Vaults]), mbInformation, MB_OK);
end;
