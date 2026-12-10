; FOCtek AOI 学习版安装脚本（Inno Setup 6）。由 installer/build_installer.py 调用：
;   ISCC /DAppVersion=<版本> /DStageDir=<准备好的文件> /DOutDir=<输出目录> FOCtekAOI.iss
; 不需要管理员权限；默认装到 D:\FOCtekAOI（没有 D 盘时装到 用户目录\AppData\Local\FOCtekAOI）。

#ifndef AppVersion
  #define AppVersion "dev"
#endif
#ifndef StageDir
  #define StageDir "build\stage"
#endif
#ifndef OutDir
  #define OutDir "build"
#endif
#define AppName "FOCtek AOI 学习版"
#define PyW "{app}\python\pythonw.exe"
#define Launcher "{app}\app\installer\home_launch.py"

[Setup]
AppId={{08964128-74C0-416B-8E85-EF75FE8FB716}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=FOCtek AOI 项目组
VersionInfoVersion=1.0.0.0
DefaultDirName={code:DefaultInstallDir}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutDir}
OutputBaseFilename=FOCtekAOI_学习版_Setup_{#AppVersion}
SetupIconFile={#StageDir}\app.ico
UninstallDisplayIcon={app}\app.ico
Compression=lzma2/max
SolidCompression=no
LZMAUseSeparateProcess=yes
DiskSpanning=no
WizardStyle=modern
WizardSizePercent=110
InfoBeforeFile={#StageDir}\app\installer\安装前请读.txt
ExtraDiskSpaceRequired=2500000000
AllowNoIcons=yes
CloseApplications=yes
UsePreviousAppDir=yes

[Languages]
Name: "zh"; MessagesFile: "{#StageDir}\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："

[Dirs]
Name: "{app}\userdata"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "ChineseSimplified.isl"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{#PyW}"; Parameters: """{#Launcher}"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app.ico"; Comment: "检测软件：工厂界面 + 仿真设备 + 自带整盘图片"
Name: "{group}\工具箱（复核 · 标注 · 对中 · LabelMe）"; Filename: "{#PyW}"; Parameters: """{#Launcher}"" --toolbox"; WorkingDir: "{app}\app"; IconFilename: "{app}\app.ico"
Name: "{group}\教学版（显示设备仿真监视）"; Filename: "{#PyW}"; Parameters: """{#Launcher}"" --monitor"; WorkingDir: "{app}\app"; IconFilename: "{app}\app.ico"
Name: "{group}\使用说明书"; Filename: "{app}\说明书"
Name: "{group}\示例整盘图片"; Filename: "{app}\data\示例整盘"
Name: "{group}\修复运行库"; Filename: "{#PyW}"; Parameters: """{#Launcher}"" --setup"; WorkingDir: "{app}\app"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{#PyW}"; Parameters: """{#Launcher}"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app.ico"; Tasks: desktopicon
Name: "{userdesktop}\AOI 工具箱"; Filename: "{#PyW}"; Parameters: """{#Launcher}"" --toolbox"; WorkingDir: "{app}\app"; IconFilename: "{app}\app.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\python.exe"; Parameters: """{app}\app\installer\setup_env.py"""; WorkingDir: "{app}\app"; StatusMsg: "正在从国内镜像下载运行库（约 350 MB），请在黑色窗口里查看进度……"; Flags: waituntilterminated
Filename: "{#PyW}"; Parameters: """{#Launcher}"""; WorkingDir: "{app}\app"; Description: "立即启动 {#AppName}"; Flags: postinstall nowait skipifsilent
Filename: "{app}\说明书"; Description: "打开使用说明书"; Flags: postinstall shellexec skipifsilent unchecked

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: """{#Launcher}"" --stop-db"; WorkingDir: "{app}\app"; Flags: runhidden waituntilterminated; RunOnceId: "StopDB"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python\Lib"
Type: filesandordirs; Name: "{app}\python\Scripts"
Type: files; Name: "{app}\python\.deps_ok"
Type: filesandordirs; Name: "{app}\userdata\pycache"
Type: filesandordirs; Name: "{app}\app\logs"

[Code]
function GetDriveType(lpRootPathName: String): Integer;
  external 'GetDriveTypeW@kernel32.dll stdcall';

function IsAsciiPath(const S: String): Boolean;
var
  i: Integer;
begin
  Result := True;
  for i := 1 to Length(S) do
    if (Ord(S[i]) > 126) or (S[i] = ' ') then
    begin
      Result := False;
      Exit;
    end;
end;

function DefaultInstallDir(Param: String): String;
begin
  if DirExists('D:\') and (GetDriveType('D:\') = 3) then
    Result := 'D:\FOCtekAOI'
  else
  begin
    Result := ExpandConstant('{localappdata}') + '\FOCtekAOI';
    if not IsAsciiPath(Result) then
      Result := 'C:\FOCtekAOI';
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    if not IsAsciiPath(WizardDirValue) then
    begin
      MsgBox('安装路径里不能有中文或空格（数据库程序不支持）。' + #13#10 + #13#10 +
             '请改成类似 D:\FOCtekAOI 的路径。', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

var
  DeleteUserData: Boolean;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  DeleteUserData := MsgBox('是否同时删除检测记录（数据库、检测结果图、日志）？' + #13#10 + #13#10 +
    '选“是”：全部删除，不留痕迹。' + #13#10 + '选“否”：保留这些数据，以后重新安装还能看到。',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DeleteUserData then
  begin
    DelTree(ExpandConstant('{app}\userdata'), True, True, True);
    DelTree(ExpandConstant('{app}\app\sil_data'), True, True, True);
  end;
end;
