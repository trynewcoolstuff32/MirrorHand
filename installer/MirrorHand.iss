; SPDX-License-Identifier: FSL-1.1-MIT
; The installer of MirrorHand, for Inno Setup 7. build.py compiles it and passes Tree, Out and Version. Reasons: docs/adr/0021-installer.md
#ifndef Name
  #define Name "MirrorHand"
  #define Id "MirrorHand"
  #define Run "Software\Microsoft\Windows\CurrentVersion\Run"
#endif
#ifndef SetupName
  #define SetupName "MirrorHand-Setup-" + Version
#endif
; What Windows says about a program that somebody has started with «Run as administrator» although it would run without: TokenElevationTypeFull
#ifndef Elevated
  #define Elevated 2
#endif
#ifndef Packing
  #define Packing "lzma2/ultra64"
  #define Dictionary 65536
#endif

[Setup]
AppId={#Id}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher=MirrorHand
AppPublisherURL=https://github.com/trynewcoolstuff32/MirrorHand
VersionInfoVersion={#Version}
UninstallDisplayName={#Name}
UninstallDisplayIcon={app}\MirrorHand.ico
SetupIconFile={#Tree}\MirrorHand.ico
WizardSmallImageFile={#Out}\icon.png
WizardSmallImageFileDynamicDark={#Out}\icon.png
OutputDir={#Out}
OutputBaseFilename={#SetupName}
Compression={#Packing}
SolidCompression=yes
LZMAUseSeparateProcess=yes
; In KB. The compiler needs 11 times as much memory, the PC of the person this much.
LZMADictionarySize={#Dictionary}
LZMANumBlockThreads=1
SetupArchitecture=x64
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
PrivilegesRequired=lowest
SetupMutex={#Id}Setup
DefaultDirName={autopf}\{#Name}
; One page with two check marks, then it installs and starts.
ShowLanguageDialog=no
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
WizardStyle=modern dynamic
; Ends the running parts itself, see EndAll. Windows' own way knows neither the service nor the MCP servers.
CloseApplications=no
; Every program it starts would inherit this, and then MirrorHand could not follow links in the folders of the person.
RedirectionGuard=no

[Languages]
Name: en; MessagesFile: compiler:Default.isl
Name: de; MessagesFile: compiler:Languages\German.isl

[Tasks]
Name: autostart; Description: {cm:Autostart}
Name: firewall; Description: {cm:Firewall}

[Dirs]
; Goes even if it was there before, as after an installation that was killed. Only if nothing else is in it.
Name: {app}; Flags: uninsalwaysuninstall

[Files]
; First, because unpacking one file unpacks everything before it.
Source: {#Out}\questions-*.png; Flags: dontcopy
Source: {#Tree}\*; Excludes: \python\python.exe; DestDir: {app}; Flags: ignoreversion recursesubdirs
; Comes last. An AI program that starts its MCP server in the middle of an update finds nothing instead of one half of each version.
Source: {#Tree}\python\python.exe; DestDir: {app}\python; Flags: ignoreversion

[Icons]
; Windows shows the messages of a program only if a link in the start menu carries its ID.
Name: {autoprograms}\{#Name}; Filename: {app}\MirrorHand.exe; IconFilename: {app}\MirrorHand.ico; AppUserModelID: {#Id}
; «Send to > iPhone» of the Explorer. pythonw.exe opens no console.
Name: {usersendto}\iPhone; Filename: {app}\python\pythonw.exe; Parameters: -m mirrorhand send; IconFilename: {app}\MirrorHand.ico

[Registry]
Root: HKCU; Subkey: {#Run}; ValueType: string; ValueName: {#Name}; ValueData: """{app}\MirrorHand.exe"" --background"; Tasks: autostart
Root: HKCU; Subkey: {#Run}; ValueType: none; ValueName: {#Name}; Flags: deletevalue; Tasks: not autostart

[Run]
; As early as possible, while the person is still there to answer. MirrorHand itself prepares the first start, during the settings on the iPhone.
Filename: {app}\python\python.exe; Parameters: -m mirrorhand.setup firewall; Flags: runhidden; StatusMsg: {cm:Asking}; Check: AsksFirewall
Filename: {app}\MirrorHand.exe; Flags: nowait
Filename: {app}\python\python.exe; Parameters: -m mirrorhand.update clean; Flags: nowait runhidden

[UninstallDelete]
Type: filesandordirs; Name: {app}\python
Type: filesandordirs; Name: {app}\mirrorhand
Type: filesandordirs; Name: {app}\uxplay
Type: filesandordirs; Name: {app}\MirrorHand.old

[CustomMessages]
en.Autostart=Start MirrorHand with Windows
de.Autostart=MirrorHand mit Windows starten
en.Firewall=Let the iPhone reach this PC in private networks (Windows firewall)
de.Firewall=Das iPhone im privaten WLAN zu diesem PC lassen (Windows-Firewall)
en.Questions=Windows is going to ask. Choose "Yes", and "Allow" if it asks a second time:
de.Questions=Windows fragt gleich nach. Wähle «Ja», und «Zulassen», falls es ein zweites Mal fragt:
en.Asking=Windows is about to ask about the firewall. Choose Yes.
de.Asking=Windows fragt gleich wegen der Firewall. Wähle Ja.
en.InUse=A part of MirrorHand is still in use: %1. Close the program that uses it, then try again.
de.InUse=Ein Teil von MirrorHand wird noch benutzt: %1. Schliesse das Programm, das ihn benutzt, und versuche es noch einmal.
en.Settings=Delete your settings, the pairing and your skills too? If you install MirrorHand again later, it will start from the beginning.
de.Settings=Auch deine Einstellungen, die Koppelung und deine Skills löschen? Installierst du MirrorHand später wieder, beginnt es dann von vorn.
en.Rules=The Windows firewall may still have rules named MirrorHand, for example because Windows did not get a "Yes". To delete them: Windows Defender Firewall > Advanced settings > Inbound Rules.
de.Rules=In der Windows-Firewall stehen vielleicht noch Regeln mit dem Namen MirrorHand, zum Beispiel weil Windows kein «Ja» bekommen hat. So löschst du sie: Windows Defender Firewall > Erweiterte Einstellungen > Eingehende Regeln.
en.Unclean=A part of MirrorHand did not start any more, so two things may be left. In the settings of AI programs, such as Claude or Codex: the server mirrorhand. In the Windows firewall, under Advanced settings > Inbound Rules: rules named MirrorHand. You can delete both.
de.Unclean=Ein Teil von MirrorHand ist nicht mehr gestartet, darum bleibt vielleicht zweierlei zurück. In den Einstellungen von KI-Programmen wie Claude oder Codex: der Server mirrorhand. In der Windows-Firewall unter Erweiterte Einstellungen > Eingehende Regeln: Regeln mit dem Namen MirrorHand. Beides kannst du löschen.
en.Administrator=Please start this file with a double click, not with "Run as administrator". MirrorHand is installed only for the person who is signed in and does not need these rights.
de.Administrator=Bitte starte diese Datei mit einem Doppelklick, nicht mit «Als Administrator ausführen». MirrorHand wird nur für die angemeldete Person installiert und braucht diese Rechte nicht.

[Messages]
en.WizardSelectTasks=MirrorHand
en.SelectTasksDesc=Your iPhone on this PC.
en.SelectTasksLabel2=
de.WizardSelectTasks=MirrorHand
de.SelectTasksDesc=Dein iPhone auf diesem PC.
de.SelectTasksLabel2=

[Code]
var
  Ids: array of DWORD; { of the programs that Running found }
  Last: String; { name of one of them, or of another part that is in use }
  App, Before: String; { during an update: the folder, and where the version before lies in it }
  Again: Boolean; { MirrorHand was running, so it has to run again if this setup fails }
  Broken: String; { the empty list of an uninstaller that an installation which was killed has left, until this one has done better }

function EnumProcesses(var First: DWORD; Size: DWORD; var Used: DWORD): BOOL; external 'K32EnumProcesses@kernel32.dll stdcall';
function OpenProcess(Access: DWORD; Inherit: BOOL; Id: DWORD): THandle; external 'OpenProcess@kernel32.dll stdcall';
function QueryFullProcessImageName(Process: THandle; Flags: DWORD; Path: String; var Size: DWORD): BOOL; external 'QueryFullProcessImageNameW@kernel32.dll stdcall';
function TerminateProcess(Process: THandle; Code: DWORD): BOOL; external 'TerminateProcess@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): BOOL; external 'CloseHandle@kernel32.dll stdcall';
function GetCurrentProcess: THandle; external 'GetCurrentProcess@kernel32.dll stdcall';
function OpenProcessToken(Process: THandle; Access: DWORD; var Token: THandle): BOOL; external 'OpenProcessToken@advapi32.dll stdcall';
function GetTokenInformation(Token: THandle; Kind: Integer; var Value: DWORD; Size: DWORD; var Used: DWORD): BOOL; external 'GetTokenInformation@advapi32.dll stdcall';
function AttachConsole(Id: DWORD): BOOL; external 'AttachConsole@kernel32.dll stdcall';
function FreeConsole: BOOL; external 'FreeConsole@kernel32.dll stdcall';
function SetConsoleCtrlHandler(Handler: NativeInt; Add: BOOL): BOOL; external 'SetConsoleCtrlHandler@kernel32.dll stdcall';
function GenerateConsoleCtrlEvent(Event, Group: DWORD): BOOL; external 'GenerateConsoleCtrlEvent@kernel32.dll stdcall';

{ Is there a MirrorHand in this folder already? Without it, folders with these names belong to somebody else. }
function Ours: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\mirrorhand\__init__.py'));
end;

{ Nothing if the program has ended in the meantime or belongs to somebody else }
function PathOf(Id: DWORD): String;
var
  Process: THandle;
  Size: DWORD;
begin
  Process := OpenProcess($1000, False, Id);
  if Process <> 0 then begin
    Size := 1000;
    Result := StringOfChar(' ', Size);
    if QueryFullProcessImageName(Process, 0, Result, Size) then
      SetLength(Result, Size)
    else
      Result := '';
    CloseHandle(Process);
  end;
end;

{ Fills Ids with the programs that run from this folder, except for the uninstaller itself. Others with the same names do not count. }
function Running(Name: String): Boolean;
var
  All: array of DWORD;
  Used: DWORD;
  Path, Folder: String;
  I: Integer;
begin
  SetArrayLength(Ids, 0);
  SetArrayLength(All, 10000);
  EnumProcesses(All[0], 40000, Used);
  Folder := AddBackslash(ExpandConstant('{app}'));
  for I := 0 to Used div 4 - 1 do begin
    Path := PathOf(All[I]);
    if (CompareText(Copy(Path, 1, Length(Folder)), Folder) = 0) and (CompareText(Path, ExpandConstant('{uninstallexe}')) <> 0)
      and ((Name = '') or (CompareText(ExtractFileName(Path), Name) = 0)) then begin
      SetArrayLength(Ids, GetArrayLength(Ids) + 1);
      Ids[GetArrayLength(Ids) - 1] := All[I];
      Last := ExtractFileName(Path);
    end;
  end;
  Result := GetArrayLength(Ids) > 0;
end;

{ Ctrl+C lets UxPlay tell the network that it is gone. Else the iPhone offers this PC for up to 75 minutes more. }
procedure SayGoodbye;
var
  I: Integer;
begin
  if Running('uxplay.exe') then begin
    for I := 0 to GetArrayLength(Ids) - 1 do
      if AttachConsole(Ids[I]) then begin
        SetConsoleCtrlHandler(0, True);
        GenerateConsoleCtrlEvent(0, 0);
        FreeConsole;
      end;
    I := 0;
    while (I < 15) and Running('uxplay.exe') do begin
      Sleep(200);
      I := I + 1;
    end;
  end;
end;

{ On a busy PC, a window that was ended kept its exe for up to 13 s, and Running no longer saw it. }
function Held(Name: String): Boolean;
begin
  Name := ExpandConstant('{app}\') + Name;
  Result := False;
  if FileExists(Name) then
    try
      TFileStream.Create(Name, fmOpenReadWrite or fmShareDenyNone).Free;
    except
      Last := ExtractFileName(Name);
      Result := True;
    end;
end;

{ Again and again for 30 s, because one of them may start another one in the meantime. Returns an error message or nothing. }
function EndAll: String;
var
  Round, I: Integer;
  Process: THandle;
begin
  SayGoodbye;
  for Round := 1 to 150 do begin
    Result := '';
    if not (Running('') or Held('MirrorHand.exe') or Held('python\python.exe') or Held('uxplay\bin\uxplay.exe')) then
      Exit;
    Result := FmtMessage(CustomMessage('InUse'), [Last]);
    for I := 0 to GetArrayLength(Ids) - 1 do begin
      Process := OpenProcess(1, False, Ids[I]);
      if Process <> 0 then begin
        TerminateProcess(Process, 0);
        CloseHandle(Process);
      end;
    end;
    Sleep(200);
  end;
end;

{ Moves a version from one folder into the other, over whatever is there. Stops at a part that is in use. }
function Moved(Source, Target: String): Boolean;
var
  Parts: TArrayOfString;
  I: Integer;
begin
  Result := True;
  Parts := ['python', 'mirrorhand', 'uxplay', 'vscode', 'licenses', 'MirrorHand.exe', 'MirrorHand.ico'];
  for I := 0 to GetArrayLength(Parts) - 1 do
    if Result and (DirExists(Source + Parts[I]) or FileExists(Source + Parts[I])) then begin
      Last := Parts[I];
      DelTree(Target + Parts[I], True, True, True);
      Result := RenameFile(Source + Parts[I], Target + Parts[I]);
    end;
end;

function Link: String;
begin
  Result := ExpandConstant('{autoprograms}\{#Name}.lnk');
end;

{ Each round moves what is still aside. A virus scanner may hold a file for a moment. }
procedure MoveBack;
var
  Round: Integer;
begin
  Round := 0;
  while not Moved(Before, App) and (Round < 10) do begin
    Sleep(1000);
    Round := Round + 1;
  end;
  CopyFile(Before + 'link', Link, False); { a setup that fails late has deleted it }
  DeleteFile(Before + 'link');
  RemoveDir(Before);
  Before := '';
end;

{ An installation that was killed, for example by an empty battery, leaves an uninstaller with an empty list. Inno Setup would put a second one
  beside it, and nobody would ever delete the first. Returns the name of that list: then the parts in this folder are ours too, although not all
  are there. Only beside MirrorHand.exe or its icon, which come first: another program may have died this way in a folder that /DIR names. }
function DeleteBroken: String;
var
  Found: TFindRec;
  Uninstaller: String;
begin
  Result := '';
  if not (FileExists(App + 'MirrorHand.exe') or FileExists(App + 'MirrorHand.ico')) then
    Exit;
  if FindFirst(App + 'unins*.dat', Found) then
    try
      repeat
        if (Found.SizeLow = 0) and (Found.SizeHigh = 0) then begin
          Uninstaller := App + ChangeFileExt(Found.Name, '.exe');
          if DeleteFile(Uninstaller) or not FileExists(Uninstaller) then { else a virus scanner holds it, and the list marks it for the next time }
            DeleteFile(App + Found.Name);
          if Result = '' then
            Result := Found.Name;
        end;
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
end;

{ The version before steps aside instead of being deleted: no file of it stays among the new ones, and it can come back. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Round: Integer;
begin
  App := ExpandConstant('{app}\');
  Broken := DeleteBroken;
  Again := Running('MirrorHand.exe');
  for Round := 1 to 10 do begin
    Result := EndAll;
    if (Result <> '') or not (Ours or (Broken <> '')) then
      Exit;
    Before := App + 'MirrorHand.old\';
    ForceDirectories(Before);
    CopyFile(Link, Before + 'link', False);
    if Moved(App, Before) then
      Exit;
    Result := FmtMessage(CustomMessage('InUse'), [Last]);
    MoveBack;
    Sleep(1000);
  end;
end;

procedure CurStepChanged(Step: TSetupStep);
begin
  if Step = ssPostInstall then begin
    DelTree(App + 'MirrorHand.old', True, True, True);
    Before := '';
    Again := False;
    Broken := '';
  end;
end;

{ An update that was canceled or that failed leaves MirrorHand as it was. }
procedure DeinitializeSetup;
var
  Code: Integer;
begin
  if Before <> '' then
    MoveBack;
  if (Broken <> '') and not FileExists(App + Broken) then
    SaveStringToFile(App + Broken, '', False); { else the next one would not know any more that the parts in here are ours }
  if Again then
    Exec(App + 'MirrorHand.exe', '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

{ Shows beforehand what Windows is going to ask, and what to press. }
procedure ShowQuestions;
var
  Name: String;
  Picture: TBitmapImage;
  Words: TNewStaticText;
  List: TNewCheckListBox;
begin
  Name := 'questions-' + ActiveLanguage + '.png';
  ExtractTemporaryFile(Name);
  List := WizardForm.TasksList;
  Picture := TBitmapImage.Create(WizardForm);
  Picture.Parent := List.Parent;
  Picture.PngImage.LoadFromFile(ExpandConstant('{tmp}\') + Name);
  Picture.Stretch := True;
  Picture.Left := List.Left;
  Picture.Width := List.Width;
  Picture.Height := List.Width * Picture.PngImage.Height div Picture.PngImage.Width;
  Picture.Top := List.Top + List.Height - Picture.Height;
  Words := TNewStaticText.Create(WizardForm);
  Words.Parent := List.Parent;
  Words.Left := List.Left;
  Words.Width := List.Width;
  Words.WordWrap := True;
  Words.Caption := CustomMessage('Questions');
  Words.Top := Picture.Top - Words.Height - ScaleY(6);
  List.Height := Words.Top - List.Top - ScaleY(6);
end;

{ With the rights of an administrator, MirrorHand would run with them too, or it would be installed for that administrator. Where everything has
  them anyway, as with the built-in administrator, there is no other way, and it goes on. }
function InitializeSetup: Boolean;
var
  Token: THandle;
  Kind, Used: DWORD;
begin
  Kind := 0;
  if OpenProcessToken(GetCurrentProcess, 8, Token) then begin
    GetTokenInformation(Token, 18, Kind, 4, Used);
    CloseHandle(Token);
  end;
  Result := Kind <> {#Elevated};
  if not Result then begin
    Log(CustomMessage('Administrator'));
    SuppressibleMsgBox(CustomMessage('Administrator'), mbError, MB_OK, IDOK);
  end;
end;

procedure InitializeWizard;
begin
  ShowQuestions;
end;

{ An update keeps what the person has changed since the last one, also in the settings of MirrorHand. Only possible once the page is there:
  before that, the list of tasks is empty, and Inno Setup fills it with what was chosen at the last installation. }
procedure KeepAutostart;
begin
  if RegValueExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#Id}_is1', 'UninstallString') then
    if RegValueExists(HKCU, '{#Run}', '{#Name}') then
      WizardSelectTasks('autostart')
    else
      WizardSelectTasks('!autostart');
end;

procedure CurPageChanged(Page: Integer);
begin
  if Page = wpSelectTasks then begin
    KeepAutostart;
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
  end;
end;

{ Nobody is there to answer Windows during a silent installation. }
function AsksFirewall: Boolean;
begin
  Result := WizardIsTaskSelected('firewall') and not WizardSilent;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Problem, Rules, Left, Home: String;
  Code: Integer;
begin
  if Step <> usUninstall then
    Exit;
  Problem := EndAll;
  if Problem <> '' then begin
    SuppressibleMsgBox(Problem, mbError, MB_OK, IDOK);
    Abort;
  end;
  if not UninstallSilent then
    Rules := ' firewall';
  Left := 'Unclean';
  if Exec(ExpandConstant('{app}\python\python.exe'), '-m mirrorhand.setup uninstall' + Rules, '', SW_HIDE, ewWaitUntilTerminated, Code) then
    case Code of
      0: Left := '';
      3: Left := 'Rules';
    end;
  if Left <> '' then begin
    Log(CustomMessage(Left));
    if not UninstallSilent then
      MsgBox(CustomMessage(Left), mbInformation, MB_OK);
  end;
  RegDeleteValue(HKCU, '{#Run}', '{#Name}');
  RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run', '{#Name}');
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\AppUserModelId\{#Id}'); { MirrorHand.exe makes it for its messages }
  Home := ExpandConstant('{%USERPROFILE}\.mirrorhand');
  DelTree(Home + '\update', True, True, True);
  if DirExists(Home) then
    if (ExpandConstant('{param:settings}') = 'delete')
      or (not UninstallSilent and (MsgBox(CustomMessage('Settings'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES)) then
      DelTree(Home, True, True, True);
end;
