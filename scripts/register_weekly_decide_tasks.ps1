# Registers two Windows tasks (owner, 23 December 2026), local time, first week Friday 1 January 2027. Running it again changes nothing.
#   "LYNX weekly decide"        Friday 09:45 and 11:45, Saturday 10:00, Sunday 13:00: the decision, through run_job.
#   "LYNX weekly decide check"  Saturday 12:00, Sunday 15:00 and 18:00: reads the forward log and alerts only. It is started by python itself,
#                               not through run_job, so a job that blocks run_job cannot silence it (it runs for seconds).
# It touches no other task, unless -FixDailyOffset is given: that rewrites the start of "LYNX daily refresh" and "LYNX daily refresh retry"
# without a time zone offset (same date and time, everything else kept), so they stay at the same local time through daylight saving.
# Run it from the main checkout:   powershell -File scripts\register_weekly_decide_tasks.ps1 -WhatIf    (then without -WhatIf)
[CmdletBinding(SupportsShouldProcess = $true)]
param([switch]$FixDailyOffset)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "no python at $python : run this from the main checkout" }

# No time zone offset in these values: Windows then keeps the local time through daylight saving.
$attempts = @(
    @{ Day = 'Friday';   Start = '2027-01-01T09:45:00' },
    @{ Day = 'Friday';   Start = '2027-01-01T11:45:00' },
    @{ Day = 'Saturday'; Start = '2027-01-02T10:00:00' },
    @{ Day = 'Sunday';   Start = '2027-01-03T13:00:00' }
)
$checks = @(
    @{ Day = 'Saturday'; Start = '2027-01-02T12:00:00' },
    @{ Day = 'Sunday';   Start = '2027-01-03T15:00:00' },
    @{ Day = 'Sunday';   Start = '2027-01-03T18:00:00' }
)

function Get-Shape($task) {
    $a = @($task.Actions)[0]
    $s = $task.Settings
    $t = @($task.Triggers | ForEach-Object { "$($_.DaysOfWeek) $($_.StartBoundary) $($_.WeeksInterval) $($_.Enabled)" }) -join '; '
    "$($a.Execute) | $($a.Arguments) | $($a.WorkingDirectory) | $t | $($s.WakeToRun) $($s.StartWhenAvailable) " +
    "$($s.DisallowStartIfOnBatteries) $($s.StopIfGoingOnBatteries) $($s.ExecutionTimeLimit) $($s.MultipleInstances)"
}

function Register-LynxTask {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Name, [string]$Arguments, [object[]]$Times, [TimeSpan]$Limit)

    $action = New-ScheduledTaskAction -Execute $python -Argument $Arguments -WorkingDirectory $repo
    $triggers = foreach ($at in $Times) {
        $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $at.Day -At ([datetime]$at.Start)
        $trigger.StartBoundary = $at.Start
        $trigger
    }
    # StartWhenAvailable: a start skipped because the laptop was off runs when it is back.
    $settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit $Limit -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    $wanted = New-ScheduledTask -Action $action -Trigger $triggers -Settings $settings -Principal $principal

    $found = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($found -and (Get-Shape $found) -eq (Get-Shape $wanted)) {
        Write-Output "'$Name' is already registered like this; nothing changed."
    }
    elseif ($PSCmdlet.ShouldProcess($Name, 'Register the scheduled task')) {
        Register-ScheduledTask -TaskName $Name -InputObject $wanted -Force | Out-Null
        Write-Output "'$Name' is registered."
    }
    else {
        Write-Output "'$Name' was NOT registered. It would be:"
    }

    $shown = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if (-not $shown) { $shown = $wanted }
    Write-Output "  runs   : $(@($shown.Actions)[0].Execute) $(@($shown.Actions)[0].Arguments)"
    Write-Output "  folder : $(@($shown.Actions)[0].WorkingDirectory)"
    foreach ($at in $Times) { Write-Output "  weekly : $($at.Day) $(([datetime]$at.Start).ToString('HH:mm')) local, first $($at.Start.Substring(0, 10))" }
    Write-Output "  wake to run, run if missed, runs on battery, limit $($Limit.TotalMinutes) minutes"
}

Register-LynxTask -Name 'LYNX weekly decide' -Arguments 'scripts\run_job.py start forward_decide_scheduled' -Times $attempts `
    -Limit (New-TimeSpan -Hours 2)
Register-LynxTask -Name 'LYNX weekly decide check' -Arguments '-m scripts.forward_decide_scheduled --check-only' -Times $checks `
    -Limit (New-TimeSpan -Minutes 10)

if ($FixDailyOffset) {
    foreach ($daily in 'LYNX daily refresh', 'LYNX daily refresh retry') {
        $task = Get-ScheduledTask -TaskName $daily -ErrorAction SilentlyContinue
        if (-not $task) { Write-Output "'$daily' is not registered; nothing to change."; continue }
        $triggers = @($task.Triggers)
        $before = @($triggers | ForEach-Object { $_.StartBoundary })
        foreach ($t in $triggers) { $t.StartBoundary = $t.StartBoundary -replace '(Z|[+-]\d{2}:\d{2})$', '' }
        $after = @($triggers | ForEach-Object { $_.StartBoundary })
        Write-Output "'$daily' start before: $($before -join ', ')"
        if (($before -join ',') -eq ($after -join ',')) { Write-Output "  no offset in it; nothing changed."; continue }
        if ($PSCmdlet.ShouldProcess($daily, "Set the start to $($after -join ', ')")) {
            Set-ScheduledTask -TaskName $daily -Trigger $triggers | Out-Null
            $now = @((Get-ScheduledTask -TaskName $daily).Triggers | ForEach-Object { $_.StartBoundary })
            Write-Output "'$daily' start after : $($now -join ', ')"
        }
        else {
            Write-Output "'$daily' was NOT changed. It would start: $($after -join ', ')"
        }
    }
}
