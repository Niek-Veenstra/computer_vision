[CmdletBinding()]
param(
    [string]$Document = 'technische-documentatie.tex',
    [string]$Latexmk = 'latexmk'
)

$ErrorActionPreference = 'Stop'
if ($Document -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_-]*\.tex$') {
    throw 'Gebruik een .tex-bestandsnaam uit doc/, zonder mappen of spaties.'
}
$sourceFile = Join-Path $PSScriptRoot "doc/$Document"
if (-not (Test-Path -LiteralPath $sourceFile -PathType Leaf)) {
    throw "Document niet gevonden: $sourceFile"
}
$compiler = Get-Command $Latexmk -CommandType Application -ErrorAction SilentlyContinue
if (-not $compiler) {
    throw 'latexmk niet gevonden. Installeer TeX Live of MiKTeX met latexmk en voeg de bin-map toe aan PATH, of gebruik -Latexmk met het volledige pad.'
}
$outDir = Join-Path $PSScriptRoot 'out'
$logDir = Join-Path $PSScriptRoot 'log'
New-Item -ItemType Directory -Force -Path $outDir, $logDir | Out-Null
Copy-Item -LiteralPath $sourceFile -Destination (Join-Path $outDir $Document)
$baseName = [IO.Path]::GetFileNameWithoutExtension($Document)
$previousPath = $env:PATH
Push-Location $outDir
try {
    $env:PATH = (Split-Path $compiler.Source) + [IO.Path]::PathSeparator + $previousPath
    # Windows PowerShell 5 treats redirected native stderr as PowerShell errors.
    # Let latexmk's exit code determine whether compilation actually failed.
    $ErrorActionPreference = 'Continue'
    try {
        & $compiler.Source -pdf -no-shell-escape -interaction=nonstopmode -halt-on-error -file-line-error $Document
        $buildExitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = 'Stop'
    }
    if ($buildExitCode -ne 0) {
        throw "LaTeX-build mislukt (exitcode $buildExitCode). Zie log/$baseName.log; een bestaande PDF kan verouderd zijn."
    }
    if (-not (Test-Path -LiteralPath "$baseName.pdf")) {
        throw 'De build heeft geen PDF opgeleverd.'
    }
    Write-Host "PDF: $(Join-Path $outDir "$baseName.pdf")"
}
finally {
    if (Test-Path -LiteralPath "$baseName.log") {
        Copy-Item -LiteralPath "$baseName.log" -Destination $logDir
    }
    $env:PATH = $previousPath
    Pop-Location
}
