<#
  OSC2Gaze OpenXR API 层注册表维护（Windows）

    powershell -NoProfile -ExecutionPolicy Bypass -File layer_registry.ps1 -Action register
    powershell -NoProfile -ExecutionPolicy Bypass -File layer_registry.ps1 -Action unregister
    powershell -NoProfile -ExecutionPolicy Bypass -File layer_registry.ps1 -Action list

  为什么要动 HKLM 和顺序（实测 + Khronos loader 源码）：
    1. loader 读 Implicit 层时先枚举 HKLM，再枚举 HKCU；但进程处于高完整性
       （管理员运行的应用 / 以管理员启动的运行时）时只读 HKLM，完全不看 HKCU。
       所以只写 HKCU 的层对提权进程等于没装。
    2. 同一个键里的枚举顺序 = 值写入的先后顺序，不是字母序（实测），
       而 loader 把先找到的层放在链的最上面（离应用最近）。
       在下面的层调用 xrGetSystemProperties / xrLocateSpace 时先经过本层，
       才看得到我们注入的 supportsEyeGazeInteraction 与注视姿态。
    3. 因此注册时把自己的值删掉重加为“第一个”，其余层保持原来的相对顺序。

  -Hive CurrentUser 仅用于不需要管理员的场景 / 自测；正常注册用默认的 LocalMachine。
#>
param(
    [ValidateSet('register', 'unregister', 'list')]
    [string]$Action = 'register',
    [string]$Manifest = '',
    [string]$Key = 'SOFTWARE\Khronos\OpenXR\1\ApiLayers\Implicit',
    [ValidateSet('LocalMachine', 'CurrentUser')]
    [string]$Hive = 'LocalMachine',
    [switch]$NoElevate
)

$ErrorActionPreference = 'Stop'

if (-not $Manifest) {
    $here = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
    $Manifest = Join-Path $here 'openxr_layer.json'
}

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-Layers([string]$hiveName, [string]$keyPath) {
    $root = if ($hiveName -eq 'LocalMachine') { [Microsoft.Win32.Registry]::LocalMachine } else { [Microsoft.Win32.Registry]::CurrentUser }
    $out = @()
    $k = $null
    try {
        $k = $root.OpenSubKey($keyPath, $false)
        if ($null -eq $k) { return $out }
        foreach ($name in $k.GetValueNames()) {
            $out += [pscustomobject]@{ Name = $name; Value = [int]$k.GetValue($name) }
        }
    } finally {
        if ($k) { $k.Close() }
    }
    return $out
}

function Set-Layers([string]$hiveName, [string]$keyPath, $layers) {
    $root = if ($hiveName -eq 'LocalMachine') { [Microsoft.Win32.Registry]::LocalMachine } else { [Microsoft.Win32.Registry]::CurrentUser }
    $k = $root.CreateSubKey($keyPath)
    try {
        foreach ($n in @($k.GetValueNames())) { $k.DeleteValue($n, $false) }
        foreach ($layer in $layers) {
            $k.SetValue($layer.Name, [int]$layer.Value, [Microsoft.Win32.RegistryValueKind]::DWord)
        }
    } finally {
        if ($k) { $k.Close() }
    }
}

function Same-Path([string]$a, [string]$b) {
    return [string]::Equals($a, $b, [StringComparison]::OrdinalIgnoreCase)
}

if ($Action -eq 'list') {
    foreach ($h in 'LocalMachine', 'CurrentUser') {
        $layers = @(Get-Layers $h $Key)
        Write-Host ("--- {0} ({1}) ---" -f $h, $layers.Count)
        for ($i = 0; $i -lt $layers.Count; $i++) {
            $state = if ($layers[$i].Value -eq 0) { 'enabled ' } else { 'disabled' }
            Write-Host ("  [{0}] {1} {2}" -f $i, $state, $layers[$i].Name)
        }
        # Implicit 键里指向本层的值（OSC2Gaze）
        foreach ($l in $layers) {
            if ($l.Name -like '*osc2gaze*') { Write-Host ("      ^ ours: {0}" -f $l.Name) }
        }
    }
    exit 0
}

# 注册 / 注销 LocalMachine 需要管理员：自己提权重跑一次
if (-not $NoElevate -and $Hive -eq 'LocalMachine' -and -not (Test-Admin)) {
    $me = if ($PSCommandPath) { $PSCommandPath } else { $MyInvocation.MyCommand.Path }
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $me + '"'),
                 '-Action', $Action, '-Key', ('"' + $Key + '"'), '-Hive', $Hive)
    if ($Manifest) { $argList += @('-Manifest', ('"' + $Manifest + '"')) }
    $p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $argList -PassThru -Wait
    exit $p.ExitCode
}

$target = $Hive
$other = if ($Hive -eq 'LocalMachine') { 'CurrentUser' } else { 'LocalMachine' }
$tLayers = Get-Layers $target $Key
$oLayerList = Get-Layers $other $Key

if ($Action -eq 'register') {
    if (-not (Test-Path -LiteralPath $Manifest)) {
        Write-Host ("[错误] 找不到清单文件：{0}" -f $Manifest)
        exit 1
    }
    $dll = Join-Path (Split-Path -Parent $Manifest) 'bin\OSC2GazeLayer.dll'
    if (-not (Test-Path -LiteralPath $dll)) {
        Write-Host ("[警告] 还没编译出 DLL：{0}（先跑 build.bat）" -f $dll)
    }

    $others = @($tLayers | Where-Object { -not (Same-Path $_.Name $Manifest) })
    $disabled = @($others | Where-Object { $_.Value -ne 0 })
    $new = @([pscustomobject]@{ Name = $Manifest; Value = 0 }) + @($others)
    Set-Layers $target $Key $new

    # 另一个配置单元里有同名条目就删掉，避免同一层被加载两次
    if (@($oLayerList | Where-Object { Same-Path $_.Name $Manifest }).Count -gt 0) {
        $left = @($oLayerList | Where-Object { -not (Same-Path $_.Name $Manifest) })
        Set-Layers $other $Key $left
        Write-Host ("[清理] 已移除 {0} 里的同名条目（{1} 优先且提权进程只看 HKLM）" -f $other, $target)
    }

    Write-Host ("[完成] 已写入 {0}，并放在层链最上面（索引 0）：" -f $target)
    for ($i = 0; $i -lt $new.Count; $i++) {
        $tag = if ($i -eq 0) { '  <== OSC2Gaze' } else { '' }
        Write-Host ("  [{0}] {1}{2}" -f $i, $new[$i].Name, $tag)
    }
    if ($disabled.Count -gt 0) {
        Write-Host ("[注意] 下面这些层处于禁用状态（值=1），保持原样：")
        foreach ($d in $disabled) { Write-Host ("  {0}" -f $d.Name) }
    }
    Write-Host '重新启动 OpenXR 应用后生效。临时禁用本层：设环境变量 DISABLE_XR_API_LAYER_OSC2GAZE=1'
    exit 0
}

if ($Action -eq 'unregister') {
    $found = $false
    foreach ($pair in @(@($target, $tLayers), @($other, $oLayerList))) {
        $hiveName = $pair[0]
        $layers = @($pair[1])
        if (@($layers | Where-Object { Same-Path $_.Name $Manifest }).Count -gt 0) {
            $left = @($layers | Where-Object { -not (Same-Path $_.Name $Manifest) })
            Set-Layers $hiveName $Key $left
            Write-Host ("[完成] 已从 {0} 移除：{1}" -f $hiveName, $Manifest)
            $found = $true
        }
    }
    if (-not $found) { Write-Host ("[跳过] 两个配置单元里都没有：{0}" -f $Manifest) }
    exit 0
}
