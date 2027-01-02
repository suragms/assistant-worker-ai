; ============================================================
;  Assistant Worker — Inno Setup Installer Script
;  Build:  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\AssistantWorker.iss
;  Output: installer\Output\AssistantWorker-Setup-<version>.exe
; ============================================================

#define AppName        "JARVIS 2.0"
#define AppVersion     "2.0.0-beta.1"
#define AppPublisher   "Surag"
#define AppExeName     "AssistantWorker.exe"
#define AppId          "{{A1B2C3D4-E5F6-7890-ABCD-EF1234567890}"
; Source: the PyInstaller onedir output
#define SourceDir      "..\dist\AssistantWorker"

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion=2.0.0.1
AppPublisher={#AppPublisher}
AppPublisherURL=https://github.com/suragms/assistant-worker-ai
AppSupportURL=https://github.com/suragms/assistant-worker-ai/issues
AppUpdatesURL=https://github.com/suragms/assistant-worker-ai/releases
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; The name changed: do not keep the old Start menu folder.
UsePreviousGroup=no
LicenseFile=
; No admin required — installs per-user into %LOCALAPPDATA%\Programs
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=AssistantWorker-Setup-{#AppVersion}
SetupIconFile=..\config\assistant_worker.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Minimum Windows 10
MinVersion=10.0
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
ShowLanguageDialog=no
CloseApplications=yes
CloseApplicationsFilter=*.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon";   Description: "Create a &desktop shortcut";   GroupDescription: "Additional icons:"; Flags: unchecked
Name: "launchafter";   Description: "&Launch {#AppName} after installation"; GroupDescription: "After installation:"; Flags: unchecked

[InstallDelete]
; Shortcuts of the versions that were called Assistant Worker.
Type: files; Name: "{autodesktop}\Assistant Worker.lnk"
Type: filesandordirs; Name: "{userprograms}\Assistant Worker"
Type: filesandordirs; Name: "{commonprograms}\Assistant Worker"; Check: IsAdminInstallMode

[Files]
; Copy the entire PyInstaller onedir output
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; Start Menu
Name: "{group}\{#AppName}";           Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\config\assistant_worker.ico"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
; Desktop (optional)
Name: "{autodesktop}\{#AppName}";     Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\config\assistant_worker.ico"; Tasks: desktopicon

[Run]
; Optional: launch after install
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent; Tasks: launchafter

[UninstallRun]
; Kill the process if running before uninstall
Filename: "taskkill.exe"; Parameters: "/f /im {#AppExeName}"; Flags: runhidden; RunOnceId: "KillApp"

[UninstallDelete]
; Remove compiled Python cache that accumulates at runtime — NOT user data
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\actions\__pycache__"
Type: filesandordirs; Name: "{app}\core\__pycache__"
Type: filesandordirs; Name: "{app}\plugins\__pycache__"
; NOTE: User data in %LOCALAPPDATA%\AssistantWorker\ is intentionally
; NOT deleted here.  The user keeps their settings, reminders and memory.

[Code]
// An upgrade must not keep program files of the older version beside the new ones. Plugins a user
// put into the plugins folder stay. Settings and data live elsewhere and are not touched.
procedure RemoveOldProgramFiles;
var
  Internal, Item: String;
  Found: TFindRec;
begin
  Internal := ExpandConstant('{app}\_internal');
  if FindFirst(Internal + '\*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') and (CompareText(Found.Name, 'plugins') <> 0) then
      begin
        Item := Internal + '\' + Found.Name;
        if Found.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 then
          DelTree(Item, True, True, True)
        else
          DeleteFile(Item);
      end;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    RemoveOldProgramFiles;
end;

// Offer to remove user data on uninstall. A silent uninstall keeps it.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  UserDataDir: String;
  Response:    Integer;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    UserDataDir := ExpandConstant('{localappdata}') + '\AssistantWorker';
    if DirExists(UserDataDir) then
    begin
      Response := SuppressibleMsgBox(
        'Do you also want to remove your personal JARVIS 2.0 data?' + #13#10 +
        '(settings, reminders, memory, and history)' + #13#10#13#10 +
        UserDataDir,
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO
      );
      if Response = IDYES then
        DelTree(UserDataDir, True, True, True);
    end;
  end;
end;
