$ErrorActionPreference = 'Stop'
& node (Join-Path $PSScriptRoot 'launch.mjs') @args
exit $LASTEXITCODE
