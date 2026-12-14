$ErrorActionPreference = 'Stop'
$TaskName = 'P16-WSL-HP-Reverse-Tunnel'
$Action = New-ScheduledTaskAction -Execute 'wsl.exe' -Argument '-d cachyos -- bash -lc "systemctl --user enable --now llm-p16-to-hp-tunnel.service"'
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description 'Start P16 WSL autossh reverse tunnel to HP after Windows logon.' | Out-Null
