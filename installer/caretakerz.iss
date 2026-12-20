#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define Win64 "{app}\Voyage\Binaries\Win64"
#define ModDir "{app}\Voyage\Binaries\Win64\ue4ss\Mods\CoopSync"
; The test build (package.py never sets it) has an id of its own and needs no admin.
#ifndef AppGuid
  #define AppGuid "ABB442BC-45A3-4EFF-8AAA-4763F9B18A9D"
#endif
#ifndef Privileges
  #define Privileges "admin"
#endif

[Setup]
AppId={{{#AppGuid}}
AppName=Caretakers Multiplayer
AppVersion={#AppVersion}
AppPublisher=Bemno
AppContact=bemno@tutamail.com
AppPublisherURL=https://github.com/meigrafd/Caretakers-Multiplayer
UninstallDisplayName=Caretakers Multiplayer, co-op mod for The Last Caretaker
DefaultDirName={code:GameDir}
AppendDefaultDirName=no
DirExistsWarning=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
PrivilegesRequired={#Privileges}
OutputDir=..\dist
OutputBaseFilename=Caretakers-Multiplayer-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Messages]
SelectDirLabel3=Select the folder where The Last Caretaker is installed (it contains Voyage.exe).

[InstallDelete]
; Modules that were renamed or removed must not linger from an older version.
Type: files; Name: "{#ModDir}\Scripts\*.lua"
Type: files; Name: "{#ModDir}\coopnet.exe"
Type: filesandordirs; Name: "{#ModDir}\coopnet"
Type: filesandordirs; Name: "{#ModDir}\dlls"

[Files]
; UE4SS core is always replaced: the mod is only tested with this build.
Source: "ue4ss\dwmapi.dll"; DestDir: "{#Win64}"; Flags: ignoreversion uninsneveruninstall
Source: "ue4ss\ue4ss\UE4SS.dll"; DestDir: "{#Win64}\ue4ss"; Flags: ignoreversion uninsneveruninstall
Source: "ue4ss\ue4ss\*"; Excludes: "UE4SS.dll"; DestDir: "{#Win64}\ue4ss"; Flags: recursesubdirs onlyifdoesntexist uninsneveruninstall
Source: "..\mod\CoopSync\Scripts\*.lua"; DestDir: "{#ModDir}\Scripts"; Flags: ignoreversion
Source: "..\mod\CoopSync\coopnet\*"; DestDir: "{#ModDir}\coopnet"; Flags: ignoreversion recursesubdirs
Source: "..\mod\CoopSync\dlls\main.dll"; DestDir: "{#ModDir}\dlls"; Flags: ignoreversion
Source: "enabled.txt"; DestDir: "{#ModDir}"; Flags: ignoreversion
; The checksums a host offers its copy by (coopnet\hostupdate.py).
Source: "..\mod\CoopSync\files.txt"; DestDir: "{#ModDir}"; Flags: ignoreversion

[INI]
; coopnet checks GitHub for a newer release only when this file exists (not in the Nexus zip).
Filename: "{#ModDir}\update.ini"; Section: "update"; Key: "version"; String: "{#AppVersion}"; Flags: uninsdeletesection

[Run]
; The in-game updater runs this installer silently after the game has closed.
Filename: "steam://rungameid/1783560"; Flags: shellexec nowait runasoriginaluser; Check: RestartGame

[Code]
function RestartGame: Boolean;
begin
  Result := ExpandConstant('{param:RESTARTGAME|0}') = '1';
end;

const
  GameExe = 'Voyage\Binaries\Win64\VoyageSteam-Win64-Shipping.exe';
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#AppGuid}}_is1';

// The uninstaller of the version installed now, '' when there is none.
function InstalledUninstaller: String;
begin
  Result := '';
  if not RegQueryStringValue(HKA, UninstallKey, 'UninstallString', Result) then Exit;
  Result := RemoveQuotes(Result);
  if not FileExists(Result) then Result := '';
end;

// Started by hand with the mod already installed, the setup offers to remove it
// too: few find the entry in Windows' list of apps. The in-game updater
// runs the setup silently and is never asked.
function InitializeSetup: Boolean;
var
  Uninstaller: String;
  Code: Integer;
begin
  Result := True;
  // coopnet starts this installer and then exits; give it time to let go of its files.
  if RestartGame then Sleep(3000);
  if RestartGame or WizardSilent then Exit;
  Uninstaller := InstalledUninstaller;
  if Uninstaller = '' then Exit;
  case TaskDialogMsgBox('Caretakers Multiplayer is already installed',
    'Do you want to install version {#AppVersion} or remove the mod from the game?',
    mbConfirmation, MB_YESNOCANCEL, ['&Install / update', '&Uninstall the mod'], 0) of
    IDYES: Result := True;
    IDNO:
      begin
        Result := False;
        if not Exec(Uninstaller, '', '', SW_SHOWNORMAL, ewNoWait, Code) then
          MsgBox('The uninstaller could not be started:' + #13#10 + Uninstaller, mbError, MB_OK);
      end;
  else
    Result := False;
  end;
end;

function HasGame(Dir: String): Boolean;
begin
  Result := (Dir <> '') and FileExists(AddBackslash(Dir) + GameExe);
end;

// Steam's library list (steamapps\libraryfolders.vdf) names every library
// folder; the game is in whichever one has it. The uninstall key in the
// registry can point at an old place (seen: C:\Steam while the game was on H:).
function FromLibraries(SteamDir: String): String;
var
  Lines: TArrayOfString;
  I, P: Integer;
  Line, Lib: String;
begin
  Result := '';
  if not LoadStringsFromFile(AddBackslash(SteamDir) + 'steamapps\libraryfolders.vdf', Lines) then Exit;
  for I := 0 to GetArrayLength(Lines) - 1 do
  begin
    Line := Trim(Lines[I]);
    if Pos('"path"', Lowercase(Line)) = 1 then
    begin
      Lib := Trim(Copy(Line, 7, Length(Line)));
      P := Pos('"', Lib);
      if P > 0 then
      begin
        Lib := Copy(Lib, P + 1, Length(Lib));
        P := Pos('"', Lib);
        if P > 0 then Lib := Copy(Lib, 1, P - 1);
        StringChangeEx(Lib, '\\', '\', True);
        Lib := AddBackslash(Lib) + 'steamapps\common\Voyage';
        if HasGame(Lib) then
        begin
          Result := Lib;
          Exit;
        end;
      end;
    end;
  end;
end;

function GameDir(Param: String): String;
var
  Steam: String;
begin
  Result := '';
  if RegQueryStringValue(HKCU, 'Software\Valve\Steam', 'SteamPath', Steam) then
  begin
    StringChangeEx(Steam, '/', '\', True);
    Result := FromLibraries(Steam);
  end;
  if (Result = '') and RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath', Steam) then
    Result := FromLibraries(Steam);
  if (Result = '') and RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 1783560', 'InstallLocation', Steam) and HasGame(Steam) then
    Result := Steam;
  if Result = '' then
    Result := ExpandConstant('{commonpf32}\Steam\steamapps\common\Voyage');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and not HasGame(WizardDirValue) then
  begin
    MsgBox('The Last Caretaker was not found in this folder. Pick the folder that contains Voyage.exe.', mbError, MB_OK);
    Result := False;
  end;
end;

// ---------------------------------------------------------------- uninstall
// The [Files] entries of the mod go by themselves. Asked on top: the mod's own
// data, and UE4SS (installed with uninsneveruninstall: another mod may use it).
// The multiplayer worlds (Saved\CoopWorlds) are never touched.

// Windows does not open a DLL or exe for writing while a process runs from it.
function InUse(Name: String): Boolean;
var
  F: TFileStream;
begin
  Result := False;
  if not FileExists(Name) then Exit;
  try
    F := TFileStream.Create(Name, fmOpenReadWrite or fmShareDenyNone);
    F.Free;
  except
    Result := True;
  end;
end;

function GameRunning: Boolean;
begin
  Result := InUse(ExpandConstant('{app}\' + GameExe)) or InUse(ExpandConstant('{#ModDir}\coopnet\coopnet.exe'));
end;

// The mods that come with UE4SS itself (installer\ue4ss).
function ShippedMods: TArrayOfString;
begin
  Result := ['BPML_GenericFunctions', 'BPModLoaderMod', 'CheatManagerEnablerMod', 'ConsoleCommandsMod',
    'ConsoleEnablerMod', 'Keybinds', 'LineTraceMod', 'SplitScreenMod', 'shared'];
end;

// Names of mods somebody else put there: they still need UE4SS.
function OtherMods: String;
var
  R: TFindRec;
  Shipped: TArrayOfString;
  I: Integer;
  Known: Boolean;
begin
  Result := '';
  Shipped := ShippedMods;
  if not FindFirst(ExpandConstant('{#Win64}\ue4ss\Mods\*'), R) then Exit;
  try
    repeat
      if (R.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0) and (R.Name <> '.') and (R.Name <> '..') then
      begin
        Known := CompareText(R.Name, 'CoopSync') = 0;
        for I := 0 to GetArrayLength(Shipped) - 1 do
          if CompareText(R.Name, Shipped[I]) = 0 then Known := True;
        if not Known then
        begin
          if Result <> '' then Result := Result + ', ';
          Result := Result + R.Name;
        end;
      end;
    until not FindNext(R);
  finally
    FindClose(R);
  end;
end;

// Only what UE4SS brought or writes itself; a folder goes when nothing else is in it.
procedure RemoveUE4SS;
var
  Dir: String;
  Shipped: TArrayOfString;
  I: Integer;
begin
  Dir := ExpandConstant('{#Win64}\ue4ss\');
  Shipped := ShippedMods;
  DeleteFile(ExpandConstant('{#Win64}\dwmapi.dll'));
  DeleteFile(Dir + 'UE4SS.dll');
  DeleteFile(Dir + 'UE4SS-settings.ini');
  DeleteFile(Dir + 'UE4SS.log');
  DeleteFile(Dir + 'imgui.ini');
  DeleteFile(Dir + 'LICENSE');
  DelTree(Dir + 'UE4SS_SDK_Backends', True, True, True);
  for I := 0 to GetArrayLength(Shipped) - 1 do
    DelTree(Dir + 'Mods\' + Shipped[I], True, True, True);
  DeleteFile(Dir + 'Mods\mods.txt');
  DeleteFile(Dir + 'Mods\mods.json');
  RemoveDir(Dir + 'Mods');
  RemoveDir(Dir);
end;

function InitializeUninstall: Boolean;
begin
  Result := False;
  while GameRunning do
    if UninstallSilent or (MsgBox('The Last Caretaker is still running. Close the game, then click OK.', mbError, MB_OKCANCEL) <> IDOK) then Exit;
  // coopnet's copy of the singleplayer saves (saves.py): left behind only when
  // the last session was cut off, and put back at coopnet's next start
  // (.vakt: its name until 0.3.30).
  if not UninstallSilent and (DirExists(ExpandConstant('{localappdata}\Voyage\Saved\CoopWorlds\.guard'))
    or DirExists(ExpandConstant('{localappdata}\Voyage\Saved\CoopWorlds\.vakt'))) then
    if MsgBox('The last multiplayer session did not end cleanly, and its safety copy of your singleplayer saves has not been put back yet.' + #13#10#13#10 +
      'Better click No, start the game once with the mod, quit it and uninstall then. Uninstall anyway?', mbError, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
  Result := True;
end;

var
  DataToo, UE4SSToo: Boolean;

// Silent: only the mod goes, unless /REMOVEDATA=1 or /REMOVEUE4SS=1 is given.
procedure AskWhatElse;
var
  Others: String;
begin
  Others := OtherMods;
  if UninstallSilent then
  begin
    DataToo := ExpandConstant('{param:REMOVEDATA|0}') = '1';
    UE4SSToo := (ExpandConstant('{param:REMOVEUE4SS|0}') = '1') and (Others = '');
    Exit;
  end;
  DataToo := MsgBox('Also delete the mod''s own data?' + #13#10#13#10 +
    'That is your friend list, the host settings, what the players carry in your worlds, and the logs. ' +
    'Click No if you may install the mod again. Your multiplayer worlds and singleplayer saves stay either way.',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  if Others <> '' then
    MsgBox('The mod loader UE4SS stays, because other mods use it: ' + Others, mbInformation, MB_OK)
  else
    UE4SSToo := MsgBox('Also remove the mod loader UE4SS?' + #13#10#13#10 +
      'No other mods were found. With Yes the game runs without any mods again.', mbConfirmation, MB_YESNO) = IDYES;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then AskWhatElse;
  if CurUninstallStep = usPostUninstall then
  begin
    // Python's and Nuitka's leftovers next to coopnet.exe.
    DelTree(ExpandConstant('{#ModDir}\coopnet'), True, True, True);
    DelTree(ExpandConstant('{#ModDir}\Scripts'), True, True, True);
    DelTree(ExpandConstant('{#ModDir}\dlls'), True, True, True);
    DeleteFile(ExpandConstant('{#ModDir}\enabled.txt'));
    DeleteFile(ExpandConstant('{#ModDir}\update.ini'));
    DeleteFile(ExpandConstant('{#ModDir}\files.txt'));
    // Earlier copies and half an update from a host (coopnet\hostupdate.py).
    DelTree(ExpandConstant('{#Win64}\ue4ss\Mods\.coop-update'), True, True, True);
    DelTree(ExpandConstant('{#Win64}\ue4ss\Mods\.coop-backup\CoopSync-*'), False, True, True);
    if DataToo then DelTree(ExpandConstant('{#ModDir}'), True, True, True)
    else RemoveDir(ExpandConstant('{#ModDir}'));
    if UE4SSToo then RemoveUE4SS;
  end;
end;
