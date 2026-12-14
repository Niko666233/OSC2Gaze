# 列出 / 临时停用 / 恢复系统里其它 OpenXR 隐式层（排查用）
#
#   powershell -ExecutionPolicy Bypass -File other_layers.ps1 -Action list
#   powershell -ExecutionPolicy Bypass -File other_layers.ps1 -Action disable
#   powershell -ExecutionPolicy Bypass -File other_layers.ps1 -Action restore
#
# 背景：Khronos loader 先读 HKLM 再读 HKCU，所以 HKLM 里的层永远排在我们的
# HKCU 层「上面」（更靠近应用）。上层如果不转发某个函数，我们的层就收不到。
# disable 会把 HKLM 隐式层的值改成 1（=禁用），并在同目录留一份 .reg 备份。

param(
    [ValidateSet('list', 'disable', 'restore')]
    [string]$Action = 'list'
)

$ErrorActionPreference = 'Stop'
$key = 'HKLM:\SOFTWARE\Khronos\OpenXR\1\ApiLayers\Implicit'
$backup = Join-Path $PSScriptRoot 'other_layers_backup.reg'

function Show-Layers {
    if (-not (Test-Path $key)) { Write-Host "（没有 HKLM 隐式层键）"; return }
    $item = Get-Item $key
    Write-Host "HKLM 隐式层（0 = 启用，1 = 禁用）："
    foreach ($n in $item.GetValueNames()) {
        $v = $item.GetValue($n)
        $state = if ($v -eq 0) { '启用' } else { '禁用' }
        Write-Host ("  [{0}] {1}" -f $state, $n)
    }
}

switch ($Action) {
    'list' { Show-Layers }

    'disable' {
        if (-not (Test-Path $key)) { Write-Host '没有 HKLM 隐式层键，无需操作'; exit 0 }
        if (-not (Test-Path $backup)) {
            & reg.exe export 'HKLM\SOFTWARE\Khronos\OpenXR\1\ApiLayers\Implicit' $backup /y | Out-Null
            Write-Host "已备份到 $backup"
        } else {
            Write-Host "备份已存在，保留：$backup"
        }
        $item = Get-Item $key
        foreach ($n in $item.GetValueNames()) {
            & reg.exe add 'HKLM\SOFTWARE\Khronos\OpenXR\1\ApiLayers\Implicit' /v $n /t REG_DWORD /d 1 /f | Out-Null
            Write-Host "  已停用：$n"
        }
        Write-Host '完成。重新启动测试程序即可（不影响我们自己的 HKCU 层）。'
    }

    'restore' {
        if (-not (Test-Path $backup)) { Write-Host '没有备份可恢复'; exit 0 }
        & reg.exe import $backup | Out-Null
        Write-Host "已从 $backup 恢复"
        Show-Layers
    }
}
