$ErrorActionPreference = "Stop"
$target = Join-Path (Split-Path -Parent $PSScriptRoot) "SimpRetro4Learn"
if (Test-Path -LiteralPath $target) { throw "Already exists: $target" }
git clone https://github.com/wzhstat/SimpRetro4Learn.git $target
if ($LASTEXITCODE -ne 0) { throw "Failed to fetch SimpRetro4Learn" }
