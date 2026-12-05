# Build OrgChemBuddy desktop exe (offline: uses the built-in .NET Framework csc.exe).
# WebView2 managed SDK assemblies are embedded into the exe as resources.
# Usage:  powershell -ExecutionPolicy Bypass -File .\build.ps1
param(
    [string]$Icon = '',
    [string]$OutDir = ''
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
if ([string]::IsNullOrEmpty($Icon)) { $Icon = Join-Path $root 'retro-learn-icon.ico' }
if ([string]::IsNullOrEmpty($OutDir)) { $OutDir = $root }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $csc)) { throw "csc.exe not found: $csc" }

$lib = Join-Path $here 'lib'
$core = Join-Path $lib 'Microsoft.Web.WebView2.Core.dll'
$winforms = Join-Path $lib 'Microsoft.Web.WebView2.WinForms.dll'
$loader = Join-Path $lib 'WebView2Loader.dll'
foreach ($f in @($core, $winforms, $loader)) {
    if (-not (Test-Path -LiteralPath $f)) { throw "missing $f" }
}

$exe = Join-Path $OutDir 'OrgChemBuddy.exe'
$sources = Get-ChildItem -LiteralPath (Join-Path $here 'src') -Filter '*.cs' | Select-Object -ExpandProperty FullName

$cscArgs = @(
    '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/warn:4',
    "/out:$exe",
    "/win32icon:$Icon",
    "/win32manifest:$(Join-Path $here 'app.manifest')",
    "/r:$core", "/r:$winforms",
    '/r:System.dll', '/r:System.Core.dll', '/r:System.Drawing.dll', '/r:System.Windows.Forms.dll',
    "/resource:$core,WV2.Core.dll",
    "/resource:$winforms,WV2.WinForms.dll",
    "/resource:$loader,WV2.Loader.dll"
) + $sources

& $csc $cscArgs
if ($LASTEXITCODE -ne 0) { throw "build failed (csc exit code $LASTEXITCODE)" }

$item = Get-Item -LiteralPath $exe
$mb = [math]::Round($item.Length / 1MB, 2)
"OK -> $($item.FullName)  ($mb MB)"
