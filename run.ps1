# Uso: .\run.ps1 <comando>. Para ver los comandos: .\run.ps1 --help
# Tarea de Windows: .\run.ps1 install-task, task-status o uninstall-task
# Este archivo no lleva acentos: PowerShell 5.1 podria leerlos mal.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$taskName = 'Vispera-PremierLeague-Update'

if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Falta instalar el proyecto. Sigue los pasos de README.md.'
    exit 1
}

function Get-VisperaTask {
    Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue
}

function Install-VisperaTask {
    # Revisa cada 5 minutos que corresponde hacer. Solo gasta creditos en los horarios definidos.
    # pythonw.exe no abre ninguna ventana. Desde "src", Python encuentra el programa sin cambiar PYTHONPATH.
    $action = New-ScheduledTaskAction -Execute (Join-Path $root '.venv\Scripts\pythonw.exe') `
        -Argument '-X utf8 -m plp update --auto' -WorkingDirectory (Join-Path $root 'src')
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
    # Solo tu usuario, con la sesion iniciada y sin permisos de administrador. No despierta la PC.
    $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Action $action -Trigger $trigger `
        -Settings $settings -Principal $principal -Force `
        -Description 'Vispera: actualiza datos, cuotas piloto, pronosticos e historial.' | Out-Null
    Write-Host "Tarea creada: $taskName. Para eliminarla: .\run.ps1 uninstall-task"
}

switch ($args[0]) {
    'install-task' {
        Install-VisperaTask
        exit 0
    }
    'uninstall-task' {
        if (Get-VisperaTask) {
            Unregister-ScheduledTask -TaskName $taskName -TaskPath '\' -Confirm:$false
            Write-Host "Tarea eliminada: $taskName"
        } else {
            Write-Host 'La tarea no existe.'
        }
        exit 0
    }
    'task-status' {
        $task = Get-VisperaTask
        if (-not $task) {
            Write-Host 'La tarea no existe. Las capturas solo se haran si ejecutas .\run.ps1 update a tiempo.'
            exit 1
        }
        $info = $task | Get-ScheduledTaskInfo
        Write-Host "Estado: $($task.State). Ultima ejecucion: $($info.LastRunTime)."
        Write-Host "Resultado: $($info.LastTaskResult) (0 = correcto, 267009 = en curso). Siguiente: $($info.NextRunTime)."
        exit 0
    }
}

$previousPath = $env:PYTHONPATH
$previousUtf8 = $env:PYTHONUTF8
$code = 1
try {
    $env:PYTHONPATH = Join-Path $root 'src'
    $env:PYTHONUTF8 = '1'
    & $python -m plp @args
    $code = $LASTEXITCODE
} finally {
    # No cambia la configuracion de la ventana.
    $env:PYTHONPATH = $previousPath
    $env:PYTHONUTF8 = $previousUtf8
}
exit $code
