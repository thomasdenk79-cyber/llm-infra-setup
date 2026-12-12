[CmdletBinding()]
param(
  [string]$Repository = 'C:\edi-repos\devops\edi-ai-coding',
  [string]$SshTarget = 'p16',
  [string]$RemoteOutbox = '/srv/edi-repos/sync/incidents',
  [switch]$DryRun
)
$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $Repository)) { throw "EDI repository is missing: $Repository" }
$temp = Join-Path $env:TEMP ('edi-incidents-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $temp | Out-Null
try {
scp -r "${SshTarget}:${RemoteOutbox}" $temp
if ($LASTEXITCODE -ne 0) { throw 'copying the p16 incident outbox failed' }
$Outbox = Join-Path $temp 'incidents'
git -C $Repository pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { throw 'git pull failed' }

$changed = @()
$acknowledged = @()
Get-ChildItem -LiteralPath (Join-Path $Outbox 'incidents\live') -Filter '*.md' -File -ErrorAction Stop | ForEach-Object {
  $target = Join-Path $Repository (Join-Path 'incidents\live' $_.Name)
  New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
  $sourceHash = (Get-FileHash $_.FullName -Algorithm SHA256).Hash
  $acknowledged += $_.Name
  if ((Test-Path $target) -and ((Get-FileHash $target -Algorithm SHA256).Hash -eq $sourceHash)) { return }
  Copy-Item -LiteralPath $_.FullName -Destination $target -Force
  $changed += $target
}
if ($DryRun) { $changed | Write-Output; return }

if ($changed.Count -gt 0) {
  git -C $Repository config user.name 'Thomas Denk'
  git -C $Repository config user.email 'thomas.denk@siemens.com'
  git -C $Repository add -- incidents/live
  python $Repository\tools\okf\okf_lint.py $Repository\knowledge
  if ($LASTEXITCODE -ne 0) { throw 'OKF lint failed' }
  git -C $Repository commit -m 'Update live EDI incident notes' -m 'created with the help of GitHub Copilot (model MAI Code 2)'
  if ($LASTEXITCODE -ne 0) { throw 'git commit failed' }
  git -C $Repository push origin main
  if ($LASTEXITCODE -ne 0) { throw 'git push failed' }
}
foreach ($name in $acknowledged) {
  $remoteNote = "$RemoteOutbox/incidents/live/$name"
  $remoteReceipt = "$RemoteOutbox/receipts/$([IO.Path]::GetFileNameWithoutExtension($name)).json"
  ssh $SshTarget "rm -f '$remoteNote' '$remoteReceipt'"
  if ($LASTEXITCODE -ne 0) { throw "failed to acknowledge $name on p16" }
}
if ($changed.Count -eq 0) { Write-Output 'No queued incident note changes; consumed matching outbox notes.' }
else { Write-Output "Pushed $($changed.Count) live incident note(s)." }
} finally {
  Remove-Item -Recurse -Force $temp -ErrorAction SilentlyContinue
}
