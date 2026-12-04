# Recreate the CoverWise VM in the training subscription after a reset. PRINTS the Azure CLI commands by default;
# nothing is created unless you pass -Execute (and are signed in with `az login`).
#
#   .\scripts\deploy\azure-create-vm.ps1                       # review the plan and estimated cost
#   .\scripts\deploy\azure-create-vm.ps1 -Execute              # create (only after approval: this is billed)
#   .\scripts\deploy\azure-create-vm.ps1 -Delete -Execute      # remove everything this script created
#
# What it creates in the existing resource group (you have Contributor on "Demo" only, so no new groups):
#   one Ubuntu 24.04 VM, its OS disk, NIC, public IP and network security group (SSH from your IP only, 80/443).
#   Every resource is tagged app=coverwise so it can be found and cleaned up.
# Cost: billed per hour while the VM runs, plus the disk and public IP even when it's stopped. Check current
# prices for your region in the Azure pricing calculator before running with -Execute; deallocate or -Delete
# when the training session ends.
param(
    [string]$ResourceGroup = "Demo",
    [string]$Location = "southindia",
    [string]$VmName = "coverwise-vm",
    [string]$Size = "Standard_B2s",          # 2 vCPU / 4 GB: enough for the core stack (no AI services)
    [string]$AdminUser = "azureuser",
    [string]$SshKeyPath = "$HOME\.ssh\coverwise.pub",
    [string]$AllowSshFrom = "",              # your public IP/CIDR; detected if empty
    [int]$OsDiskGb = 30,
    [switch]$Delete,
    [switch]$Execute
)
$ErrorActionPreference = "Stop"
$tags = "app=coverwise owner=training"

if (-not $Delete) {
    if (-not $AllowSshFrom) {
        if (-not $Execute) { $AllowSshFrom = "<your-public-ip>/32" }   # dry run: don't contact anything
        else {
            try { $AllowSshFrom = (Invoke-RestMethod -Uri "https://api.ipify.org" -TimeoutSec 10).Trim() + "/32" }
            catch { throw "Could not detect your public IP: pass -AllowSshFrom <ip>/32" }
        }
    }
    if (-not (Test-Path $SshKeyPath)) {
        Write-Warning "SSH public key $SshKeyPath not found. Create one first:  ssh-keygen -t ed25519 -f $HOME\.ssh\coverwise"
    }
    $commands = @(
        "az vm create --resource-group $ResourceGroup --name $VmName --location $Location --image Ubuntu2404 --size $Size --admin-username $AdminUser --ssh-key-values `"$SshKeyPath`" --os-disk-size-gb $OsDiskGb --storage-sku StandardSSD_LRS --public-ip-sku Standard --nsg-rule NONE --tags $tags",
        "az network nsg rule create --resource-group $ResourceGroup --nsg-name ${VmName}NSG --name ssh-from-admin --priority 1000 --access Allow --protocol Tcp --direction Inbound --destination-port-ranges 22 --source-address-prefixes $AllowSshFrom",
        "az network nsg rule create --resource-group $ResourceGroup --nsg-name ${VmName}NSG --name web --priority 1010 --access Allow --protocol Tcp --direction Inbound --destination-port-ranges 80 443",
        "az vm auto-shutdown --resource-group $ResourceGroup --name $VmName --time 1730",   # 17:30 UTC daily, saves cost
        "az vm show --resource-group $ResourceGroup --name $VmName --show-details --query publicIps --output tsv"
    )
} else {
    $commands = @(
        "az resource list --resource-group $ResourceGroup --tag app=coverwise --query `"[].{name:name, type:type}`" --output table",
        "az vm delete --resource-group $ResourceGroup --name $VmName --yes",
        "az resource list --resource-group $ResourceGroup --tag app=coverwise --query `"[].id`" --output tsv | ForEach-Object { az resource delete --ids `$_ }"
    )
}

Write-Host "Plan ($(if ($Delete) {'delete'} else {'create'}) in resource group '$ResourceGroup'):" -ForegroundColor Cyan
$commands | ForEach-Object { Write-Host "  $_" }
if (-not $Execute) {
    Write-Host "`nNothing was run. Re-run with -Execute after approval (billed resources)." -ForegroundColor Yellow
    exit 0
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) { throw "Azure CLI (az) is not installed" }
az account show --query "{subscription:name, user:user.name}" --output table
if ($LASTEXITCODE -ne 0) { throw "Not signed in: run az login" }
foreach ($c in $commands) {
    Write-Host "`n> $c" -ForegroundColor DarkGray
    Invoke-Expression $c
    if ($LASTEXITCODE -ne 0) { throw "failed: $c" }
}
if (-not $Delete) {
    Write-Host "`nNext: .\scripts\deploy\push-to-vm.ps1 -VmHost <public IP above> -User $AdminUser -KeyPath $($SshKeyPath -replace '\.pub$','') -Bootstrap -Domain <IP or DNS name>" -ForegroundColor Green
}
