# Ship a committed CoverWise release to a VM over SSH and deploy it (Windows / PowerShell side).
#
#   .\scripts\deploy\push-to-vm.ps1 -VmHost 203.0.113.10 -User azureuser -KeyPath ~\.ssh\coverwise -DryRun
#   .\scripts\deploy\push-to-vm.ps1 -VmHost 203.0.113.10 -User azureuser -KeyPath ~\.ssh\coverwise -Bootstrap -Domain coverwise.example.com -Email you@example.com
#   .\scripts\deploy\push-to-vm.ps1 -VmHost 203.0.113.10 -User azureuser -KeyPath ~\.ssh\coverwise          # later updates
#   add -WithAI to -Bootstrap to also start the optional AI services (later: ssh in, bash scripts/deploy/ai-profile.sh on)
#   -ShipOnly: unpack the release and switch /opt/coverwise/app to it without deploying (for the Docker Hub flow:
#   then ssh in and run publish-images.sh and deploy.sh with IMAGE_SOURCE=hub)
#
# Packs `git archive <Ref>`: committed files only, so .env, data\, logs\ and uncommitted edits are never shipped.
# On the VM each release is unpacked into /opt/coverwise/releases/<time>-<sha>, the existing .env is carried over,
# and /opt/coverwise/app is switched to it. The last 3 releases are kept.
# Talks only to the VM you name: it creates no cloud resources and makes no paid API calls.
param(
    [Parameter(Mandatory)] [string]$VmHost,
    [string]$User = "azureuser",
    [string]$KeyPath = "",
    [string]$Ref = "HEAD",
    [switch]$Bootstrap,
    [string]$Domain = "",
    [string]$Email = "",
    [switch]$WithAI,
    [switch]$ShipOnly,
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"
$Root = Resolve-Path "$PSScriptRoot\..\.."
Set-Location $Root

if ($Bootstrap -and $ShipOnly) { throw "-ShipOnly cannot be combined with -Bootstrap" }
if ($Bootstrap -and -not $Domain) { throw "-Bootstrap needs -Domain (DNS name or the VM's public IP)" }
if ($Domain -and $Domain -notmatch '^[A-Za-z0-9.-]+$') { throw "invalid -Domain" }
if ($Email -and $Email -notmatch '^[^\s@''"]+@[^\s@''"]+$') { throw "invalid -Email" }

$sha = (git rev-parse --short $Ref).Trim()
if (-not $sha) { throw "unknown git ref: $Ref" }
$dirty = git status --porcelain --untracked-files=no
if ($dirty -and $Ref -eq "HEAD") {
    Write-Warning "You have uncommitted changes. They are NOT included: only commit $sha is shipped."
}

$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$release = "/opt/coverwise/releases/$stamp-$sha"
$archive = Join-Path $env:TEMP "coverwise-$sha.tgz"
$sshArgs = @("-o", "StrictHostKeyChecking=accept-new")
if ($KeyPath) { $sshArgs += @("-i", (Resolve-Path $KeyPath).Path) }
$target = "$User@$VmHost"

$deploy = if ($ShipOnly) {
    "echo 'Shipped only (no deploy). Next: bash scripts/deploy/publish-images.sh --dry-run'"
} elseif ($Bootstrap) {
    $tls = if ($Email) { "--email '$Email'" } else { "--no-tls" }
    $ai = if ($WithAI) { " --with-ai" } else { "" }
    "sudo bash scripts/deploy/bootstrap-vm.sh --domain '$Domain' $tls$ai"
} else {
    "bash scripts/deploy/deploy.sh"
}
$remote = @"
set -euo pipefail
sudo mkdir -p /opt/coverwise/releases && sudo chown -R `$(id -u):`$(id -g) /opt/coverwise
mkdir -p '$release' && tar xzf /tmp/coverwise-$sha.tgz -C '$release' && rm -f /tmp/coverwise-$sha.tgz
echo '$sha' > '$release/.release'
if [ -f /opt/coverwise/app/.env ]; then cp -p /opt/coverwise/app/.env '$release/.env'; fi
if [ -d /opt/coverwise/app/backups ] && [ ! -L /opt/coverwise/app/backups ]; then mv /opt/coverwise/app/backups /opt/coverwise/backups; fi
mkdir -p /opt/coverwise/backups && ln -sfn /opt/coverwise/backups '$release/backups'
ln -sfn '$release' /opt/coverwise/app
cd /opt/coverwise/app
$deploy
ls -1dt /opt/coverwise/releases/*/ | tail -n +4 | xargs -r rm -rf --
"@

Write-Host "Release $sha -> $target`:$release" -ForegroundColor Cyan
Write-Host "Remote steps:`n$remote" -ForegroundColor DarkGray
if ($DryRun) { Write-Host "`nDry run: nothing was sent." -ForegroundColor Yellow; exit 0 }

git archive --format=tar.gz -o $archive $Ref
try {
    & scp @sshArgs $archive "${target}:/tmp/coverwise-$sha.tgz"
    if ($LASTEXITCODE -ne 0) { throw "scp failed" }
    ($remote -replace "`r", "") | & ssh @sshArgs $target "bash -s"
    if ($LASTEXITCODE -ne 0) { throw "remote deploy failed (see output above; rollback: ssh in and run bash scripts/deploy/rollback.sh)" }
} finally {
    Remove-Item $archive -ErrorAction SilentlyContinue
}
Write-Host "`nDeployed $sha to $VmHost." -ForegroundColor Green
