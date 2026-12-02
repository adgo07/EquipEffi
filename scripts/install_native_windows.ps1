param(
    [Parameter(Mandatory = $false)]
    [string]$PackagePath = "",
    [string]$InstallDir = "$env:LOCALAPPDATA\EquipEffi\native",
    [switch]$CreateShortcut
)

$ErrorActionPreference = "Stop"

function Resolve-Package([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) {
        $candidate = Get-ChildItem -Path (Join-Path $PSScriptRoot "..\outputs") -Recurse -Filter "equipeffi-windows-*.zip" -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($null -eq $candidate) {
            throw "未找到Windows原生ZIP，请使用 -PackagePath 指定文件"
        }
        return $candidate.FullName
    }
    return (Resolve-Path -LiteralPath $Path -ErrorAction Stop).Path
}

$package = Resolve-Package $PackagePath
if ([IO.Path]::GetExtension($package).ToLowerInvariant() -ne ".zip") {
    throw "PackagePath必须指向.zip文件：$package"
}

$target = [IO.Path]::GetFullPath($InstallDir)
if ([string]::IsNullOrWhiteSpace($target) -or $target -eq [IO.Path]::GetPathRoot($target)) {
    throw "InstallDir不能是磁盘根目录：$target"
}
New-Item -ItemType Directory -Force -Path $target | Out-Null

# 使用临时目录展开，再以文件复制方式切换，避免ZIP损坏时破坏已有安装。
$staging = Join-Path ([IO.Path]::GetTempPath()) ("equipeffi-native-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $staging | Out-Null
try {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($package, $staging)
    $root = (Get-Item -LiteralPath (Join-Path $staging "equipeffi")).FullName
    $exe = Join-Path $root "equipeffi.exe"
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw "原生ZIP缺少 equipeffi/equipeffi.exe：$package"
    }
    # 只更新目标目录中的程序文件，不删除目标目录中用户保留的其他文件。
    # 显式映射相对路径，使首次安装和已有同名子目录的升级使用相同目标。
    Get-ChildItem -LiteralPath $root -Force -Recurse | ForEach-Object {
        $relative = $_.FullName.Substring($root.Length + 1)
        $destination = Join-Path $target $relative
        if ($_.PSIsContainer) {
            [void][IO.Directory]::CreateDirectory($destination)
        } else {
            Copy-Item -LiteralPath $_.FullName -Destination $destination -Force
        }
    }
    $installed = Join-Path $target "equipeffi.exe"
    $statusFile = Join-Path $staging "installed-status.json"
    $probe = Start-Process -FilePath $installed -ArgumentList "--status --status-file `"$statusFile`"" -WindowStyle Hidden -Wait -PassThru
    if ($probe.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $statusFile -PathType Leaf)) {
        throw "安装后状态检查失败，退出码：$($probe.ExitCode)"
    }
    $statusText = Get-Content -LiteralPath $statusFile -Raw -Encoding UTF8
    if (($statusText | ConvertFrom-Json).ready -ne $true) {
        throw "安装后程序未就绪，请检查桌面依赖和数据目录。"
    }
}
finally {
    if (Test-Path -LiteralPath $staging) {
        Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
    }
}

if ($CreateShortcut) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shortcutPath = Join-Path $desktop "EquipEffi.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $installed
    $shortcut.WorkingDirectory = $target
    $shortcut.Arguments = "--qt"
    $shortcut.Description = "EquipEffi PySide6 Qt设备能效分析"
    $shortcut.Save()
}

Write-Output "EquipEffi Windows原生包已安装到：$target"
Write-Output "启动：$installed --qt"
Write-Output $statusText.Trim()
