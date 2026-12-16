<#
.SYNOPSIS
  Confere (e opcionalmente corrige) as redes das VMs do Console Redes no VirtualBox.

.DESCRIPTION
  Roda no HOST (Windows). Por padrao so MOSTRA o que esta diferente do esperado
  e os comandos VBoxManage que corrigiriam. Com -Aplicar, executa os comandos
  nas VMs que estiverem desligadas (poweroff). VM ligada ou em estado salvo e
  ignorada: desligue-a pelo sistema convidado antes.

  Esperado:
    Servidor (Debianuse): placa 1 NAT com SSH 2222->22, placa 2 intnet "lab",
                          placa 3 host-only (host = 192.168.56.1)
    Clientes e VDI:       placa 1 NAT, placa 2 intnet "lab"

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File infra\virtualbox\configurar_vms.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File infra\virtualbox\configurar_vms.ps1 -Aplicar
#>
param(
  [string]$Servidor = "Debianuse",
  [string[]]$Clientes = @("Ubuntuuser", "vdi-base-linux", "vdi-clone-01"),
  [string]$PrefixoPool = "vdi-pool-",
  [string]$RedeInterna = "lab",
  [string]$HostOnly = "VirtualBox Host-Only Ethernet Adapter",
  [string]$HostOnlyIP = "192.168.56.1",
  [string]$VmBase = "vdi-base-linux",
  [string]$SnapshotBase = "base-vdi-pronta",
  [switch]$Aplicar
)

$ErrorActionPreference = "Stop"
$VBox = Join-Path $env:ProgramFiles "Oracle\VirtualBox\VBoxManage.exe"
if (-not (Test-Path $VBox)) { throw "VBoxManage nao encontrado em $VBox" }

$pendentes = New-Object System.Collections.Generic.List[object]

function Get-VmInfo([string]$vm) {
  $h = @{}
  & $VBox showvminfo $vm --machinereadable | ForEach-Object {
    if ($_ -match '^"?([^"=]+)"?="?(.*?)"?$') { $h[$Matches[1]] = $Matches[2] }
  }
  return $h
}

function Test-Item([string]$vm, [hashtable]$info, [string]$chave, [string]$esperado, [string[]]$correcao) {
  $atual = $info[$chave]
  if ($atual -eq $esperado) {
    Write-Host ("  [ok]        {0} = {1}" -f $chave, $atual) -ForegroundColor Green
  } else {
    Write-Host ("  [diferente] {0} = '{1}' (esperado '{2}')" -f $chave, $atual, $esperado) -ForegroundColor Yellow
    $pendentes.Add([pscustomobject]@{ Vm = $vm; Args = $correcao })
  }
}

Write-Host "VirtualBox $(& $VBox --version)" -ForegroundColor Cyan

# --- 1. Rede host-only ---------------------------------------------------
Write-Host "`n== Rede host-only" -ForegroundColor Cyan
$ifs = (& $VBox list hostonlyifs) -join "`n"
if ($ifs -match [regex]::Escape("Name:            $HostOnly") -and $ifs -match [regex]::Escape($HostOnlyIP)) {
  Write-Host "  [ok]        '$HostOnly' com IP $HostOnlyIP" -ForegroundColor Green
} else {
  Write-Host "  [faltando]  crie em: VirtualBox > Ferramentas > Rede > Host-only, IP $HostOnlyIP/24, sem DHCP" -ForegroundColor Red
}

# --- 2. Servidor ------------------------------------------------------------
Write-Host "`n== Servidor: $Servidor" -ForegroundColor Cyan
$i = Get-VmInfo $Servidor
Write-Host ("  estado: {0} | {1} vCPU | {2} MB" -f $i["VMState"], $i["cpus"], $i["memory"])
Test-Item $Servidor $i "nic1" "nat" @("modifyvm", $Servidor, "--nic1", "nat")
Test-Item $Servidor $i "nic2" "intnet" @("modifyvm", $Servidor, "--nic2", "intnet", "--intnet2", $RedeInterna)
Test-Item $Servidor $i "intnet2" $RedeInterna @("modifyvm", $Servidor, "--intnet2", $RedeInterna)
Test-Item $Servidor $i "nic3" "hostonly" @("modifyvm", $Servidor, "--nic3", "hostonly", "--hostonlyadapter3", $HostOnly)
Test-Item $Servidor $i "hostonlyadapter3" $HostOnly @("modifyvm", $Servidor, "--hostonlyadapter3", $HostOnly)
$temSsh = $i.Keys | Where-Object { $_ -like "Forwarding*" } | Where-Object { $i[$_] -match ",tcp,,2222,,22$" }
if ($temSsh) {
  Write-Host "  [ok]        NAT: SSH 127.0.0.1:2222 -> 22" -ForegroundColor Green
} else {
  Write-Host "  [diferente] NAT sem redirecionamento SSH 2222->22" -ForegroundColor Yellow
  $pendentes.Add([pscustomobject]@{ Vm = $Servidor; Args = @("modifyvm", $Servidor, "--natpf1", "SSH,tcp,,2222,,22") })
}

# --- 3. Clientes e instancias VDI ------------------------------------------
$pool = (& $VBox list vms) | ForEach-Object {
  if ($_ -match '^"([^"]+)"') { $Matches[1] }
} | Where-Object { $_ -like "$PrefixoPool*" }
foreach ($vm in @($Clientes + $pool | Select-Object -Unique)) {
  Write-Host "`n== Cliente/VDI: $vm" -ForegroundColor Cyan
  try { $i = Get-VmInfo $vm } catch { Write-Host "  VM nao encontrada" -ForegroundColor DarkGray; continue }
  Write-Host ("  estado: {0} | {1} vCPU | {2} MB" -f $i["VMState"], $i["cpus"], $i["memory"])
  Test-Item $vm $i "nic1" "nat" @("modifyvm", $vm, "--nic1", "nat")
  Test-Item $vm $i "nic2" "intnet" @("modifyvm", $vm, "--nic2", "intnet", "--intnet2", $RedeInterna)
  Test-Item $vm $i "intnet2" $RedeInterna @("modifyvm", $vm, "--intnet2", $RedeInterna)
}

# --- 4. Imagem-base ---------------------------------------------------------
Write-Host "`n== Imagem-base: $VmBase" -ForegroundColor Cyan
$snaps = (& $VBox snapshot $VmBase list --machinereadable 2>$null) -join "`n"
if ($snaps -match [regex]::Escape("=`"$SnapshotBase`"")) {
  Write-Host "  [ok]        snapshot '$SnapshotBase' existe" -ForegroundColor Green
} else {
  Write-Host "  [faltando]  snapshot '$SnapshotBase' (veja docs/vdi/politica-imagem-base.md)" -ForegroundColor Red
}
Write-Host "  Obs.: clones vinculados herdam a rede gravada NO SNAPSHOT. Se o snapshot foi" -ForegroundColor DarkGray
Write-Host "  tirado com a placa 2 em outra rede, cada clone novo precisa de --intnet2 $RedeInterna." -ForegroundColor DarkGray

# --- 5. Correcoes -------------------------------------------------------------
Write-Host "`n== Correcoes" -ForegroundColor Cyan
if ($pendentes.Count -eq 0) { Write-Host "  Nada a corrigir." -ForegroundColor Green; exit 0 }
foreach ($p in $pendentes) {
  $cmd = "VBoxManage " + (($p.Args | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join " ")
  if (-not $Aplicar) { Write-Host "  $cmd"; continue }
  $estado = (Get-VmInfo $p.Vm)["VMState"]
  if ($estado -ne "poweroff" -and $estado -ne "aborted") {
    Write-Host "  [pulado] $($p.Vm) esta '$estado' - desligue a VM e rode de novo: $cmd" -ForegroundColor Yellow
    continue
  }
  & $VBox @($p.Args)
  Write-Host "  [aplicado] $cmd" -ForegroundColor Green
}
if (-not $Aplicar) { Write-Host "`nNada foi alterado. Rode com -Aplicar para executar os comandos acima." -ForegroundColor Cyan }
