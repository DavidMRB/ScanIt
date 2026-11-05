<#
.SYNOPSIS
  Permite que el iPhone alcance el backend de ScanIt que corre en WSL2 (solo red local de desarrollo).

.DESCRIPTION
  1. Activa el modo de red "mirrored" de WSL2 en %USERPROFILE%\.wslconfig: WSL usa las mismas IPs que
     Windows, asi que el backend se alcanza en la IP del adaptador conectado (Ethernet o Wi-Fi) sin
     reenvios de puertos que cambian en cada reinicio de WSL.
  2. Crea reglas de firewall de entrada SOLO para TCP <Port>, SOLO en redes de perfil Privado y solo
     desde la subred local: una en el Firewall de Windows y otra en el firewall de Hyper-V (el que
     filtra el trafico hacia WSL en modo mirrored).
  3. Informa del perfil de cada red conectada. Con -SetPrivate cambia a Privada las que esten como
     Publica (en una red Publica la regla no se aplica y el iPhone no conecta).

  El backend no tiene autenticacion: no lo uses en redes publicas ni lo expongas a Internet.
  Es idempotente: se puede ejecutar varias veces. -Remove deshace los cambios (vuelve a NAT).

.EXAMPLE
  # PowerShell como Administrador:
  powershell -ExecutionPolicy Bypass -File \\wsl.localhost\Ubuntu\home\david\ScanIt\scripts\windows\expose-backend-lan.ps1 -SetPrivate

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File ...\expose-backend-lan.ps1 -Remove
#>
#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [int]$Port = 8000,
    # Cambia a Privada las redes conectadas que esten como Publica.
    [switch]$SetPrivate,
    # Ejecuta "wsl --shutdown" al terminar (cierra todas las ventanas de WSL abiertas).
    [switch]$RestartWsl,
    # Deshace: borra las reglas y quita networkingMode de .wslconfig (WSL vuelve a NAT).
    [switch]$Remove,
    [string]$WslConfigPath = (Join-Path $env:USERPROFILE '.wslconfig')
)

$ErrorActionPreference = 'Stop'
$RuleName = "ScanIt-Backend-TCP-$Port"
$RuleDisplay = "ScanIt backend (TCP $Port, solo red privada)"
# Identificador fijo de las VMs de WSL en el firewall de Hyper-V (documentacion de Microsoft).
$WslVmCreatorId = '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}'

function Set-WslNetworkingMode {
    param([string]$Mode)   # $null = quitar la clave
    $lines = @()
    if (Test-Path $WslConfigPath) {
        $backup = "$WslConfigPath.bak-$(Get-Date -Format yyyyMMdd-HHmmss)"
        Copy-Item $WslConfigPath $backup
        Write-Host "Copia de seguridad: $backup"
        $lines = @(Get-Content $WslConfigPath)
    }
    $out = New-Object System.Collections.Generic.List[string]
    $section = ''
    $inserted = $false
    $hasWsl2 = $false
    foreach ($line in $lines) {
        $trim = $line.Trim()
        if ($trim -match '^\[(.+)\]$') {
            if ($section -eq 'wsl2' -and $Mode -and -not $inserted) { $out.Add("networkingMode=$Mode"); $inserted = $true }
            $section = $Matches[1].Trim().ToLower()
            if ($section -eq 'wsl2') { $hasWsl2 = $true }
            $out.Add($line)
            continue
        }
        if ($section -eq 'wsl2' -and $trim -match '^networkingMode\s*=') {
            if ($Mode -and -not $inserted) { $out.Add("networkingMode=$Mode"); $inserted = $true }
            continue
        }
        $out.Add($line)
    }
    if ($Mode -and -not $inserted) {
        if (-not $hasWsl2) { $out.Add('[wsl2]') }
        $out.Add("networkingMode=$Mode")
    }
    # WSL lee .wslconfig como UTF-8; sin BOM para evitar problemas con la primera seccion.
    [System.IO.File]::WriteAllLines($WslConfigPath, [string[]]$out, (New-Object System.Text.UTF8Encoding $false))
    Write-Host "Actualizado $WslConfigPath"
}

function Remove-ScanItRules {
    Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    if (Get-Command Get-NetFirewallHyperVRule -ErrorAction SilentlyContinue) {
        Get-NetFirewallHyperVRule -Name $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallHyperVRule
    }
}

function Get-ConnectedProfiles {
    Get-NetConnectionProfile | Where-Object {
        $_.InterfaceAlias -notlike 'vEthernet*' -and
        ($_.IPv4Connectivity -eq 'Internet' -or $_.IPv4Connectivity -eq 'LocalNetwork')
    }
}

if ($Remove) {
    Remove-ScanItRules
    Set-WslNetworkingMode -Mode $null
    Write-Host "Reglas '$RuleName' eliminadas y networkingMode quitado (WSL vuelve a NAT)."
    Write-Host "Ejecuta 'wsl --shutdown' para aplicar el cambio de red."
    exit 0
}

# 1. Modo de red mirrored.
Set-WslNetworkingMode -Mode 'mirrored'

# 2. Firewall de Windows y de Hyper-V (idempotente: se recrean).
Remove-ScanItRules
New-NetFirewallRule -Name $RuleName -DisplayName $RuleDisplay -Direction Inbound -Protocol TCP `
    -LocalPort $Port -Action Allow -Profile Private -RemoteAddress LocalSubnet | Out-Null
Write-Host "Regla del Firewall de Windows creada: $RuleDisplay"

$hyperV = Get-Command New-NetFirewallHyperVRule -ErrorAction SilentlyContinue
if (-not $hyperV) {
    throw "Este Windows no tiene New-NetFirewallHyperVRule (firewall de Hyper-V). El modo mirrored necesita Windows 11 22H2 o posterior."
}
$hvArgs = @{
    Name        = $RuleName
    DisplayName = $RuleDisplay
    Direction   = 'Inbound'
    VMCreatorId = $WslVmCreatorId
    Protocol    = 'TCP'
    LocalPorts  = $Port
}
if ($hyperV.Parameters.ContainsKey('Action')) { $hvArgs.Action = 'Allow' }
if ($hyperV.Parameters.ContainsKey('Profiles')) {
    $hvArgs.Profiles = 'Private'
} else {
    Write-Warning "Esta version del firewall de Hyper-V no permite limitar la regla a redes privadas; la limita el Firewall de Windows."
}
New-NetFirewallHyperVRule @hvArgs | Out-Null
Write-Host "Regla del firewall de Hyper-V (WSL) creada."

# 3. Perfil de red de los adaptadores conectados.
$profiles = @(Get-ConnectedProfiles)
if ($profiles.Count -eq 0) { Write-Warning "No hay ninguna red conectada." }
foreach ($p in $profiles) {
    if ($p.NetworkCategory -eq 'Public') {
        if ($SetPrivate) {
            Set-NetConnectionProfile -InterfaceIndex $p.InterfaceIndex -NetworkCategory Private
            Write-Host "Red '$($p.Name)' ($($p.InterfaceAlias)) cambiada a Privada."
        } else {
            Write-Warning "La red '$($p.Name)' ($($p.InterfaceAlias)) es Publica: el iPhone NO conectara. Vuelve a ejecutar con -SetPrivate o cambiala en Configuracion > Red e Internet."
        }
    } else {
        Write-Host "Red '$($p.Name)' ($($p.InterfaceAlias)): $($p.NetworkCategory)."
    }
}

# IPs a usar en la app (adaptadores conectados con puerta de enlace).
Write-Host ""
Write-Host "IPs del PC en la red local (usa la del adaptador conectado en SCANIT_API_BASE_URL):"
Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } | ForEach-Object {
    Write-Host ("  {0,-12} http://{1}:{2}" -f $_.InterfaceAlias, $_.IPv4Address.IPAddress, $Port)
}

if ($RestartWsl) {
    wsl.exe --shutdown
    Write-Host "WSL detenido; se reinicia con la nueva red al abrirlo de nuevo."
} else {
    Write-Host ""
    Write-Host "Falta aplicar el modo de red: ejecuta 'wsl --shutdown' (cierra todas las ventanas de WSL) y vuelve a abrir WSL."
}
Write-Host "Luego, en WSL:  SCANIT_HOST=0.0.0.0 scripts/run-backend.sh"
Write-Host "Prueba desde Safari en el iPhone:  http://<IP de arriba>:$Port/docs"
