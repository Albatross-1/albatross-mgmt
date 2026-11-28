[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._@()+-]*$')]
    [string]$SshHost,

    [ValidateRange(1, 65535)]
    [int]$LocalPort = 8080,

    [ValidateRange(1, 65535)]
    [int]$GuestPort = 8080,

    [switch]$Run
)

$ErrorActionPreference = 'Stop'
$ssh = (Get-Command ssh.exe -CommandType Application).Source

if ($Run) {
    $forward = '127.0.0.1:{0}:127.0.0.1:{1}' -f $LocalPort, $GuestPort
    $arguments = @(
        '-N', '-T', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes',
        '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3',
        '-o', 'ConnectTimeout=8', '-L', $forward, $SshHost
    )
    $process = Start-Process -FilePath $ssh -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    exit $process.ExitCode
}

$taskName = 'Albatross MGMT SSH Tunnel'
$description = 'Forward the Albatross management gateway through an existing OpenSSH host.'
$installDir = Join-Path $env:LOCALAPPDATA 'Albatross'
$installedScript = Join-Path $installDir 'windows-mgmt-tunnel.ps1'
$powerShell = (Get-Command powershell.exe -CommandType Application).Source
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -File "{0}" -Run -SshHost "{1}" -LocalPort {2} -GuestPort {3}' -f $installedScript, $SshHost, $LocalPort, $GuestPort
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue

if ($existing) {
    if ($existing.Description -ne $description) {
        throw "A different task already uses the name '$taskName'."
    }
    if ($existing.State -eq 'Running') {
        if ($existing.Actions.Execute -eq $powerShell -and $existing.Actions.Arguments -eq $arguments) {
            return
        }
        throw "Stop '$taskName' before changing its SSH host or ports."
    }
}

if (Get-NetTCPConnection -State Listen -LocalPort $LocalPort -ErrorAction SilentlyContinue) {
    throw "Windows TCP port $LocalPort is already in use."
}

if ($PSCmdlet.ShouldProcess($taskName, "Register the SSH tunnel from Windows port $LocalPort to VM port $GuestPort")) {
    New-Item -ItemType Directory -Path $installDir -Force | Out-Null
    if ($PSCommandPath -ne $installedScript) {
        Copy-Item -LiteralPath $PSCommandPath -Destination $installedScript -Force
    }
    $currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action = New-ScheduledTaskAction -Execute $powerShell -Argument $arguments
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
    $principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval ([TimeSpan]::FromMinutes(1))
    Register-ScheduledTask -TaskName $taskName -Description $description -Action $action -Trigger $trigger `
        -Principal $principal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName $taskName
}
