[CmdletBinding()]
param([Parameter(Mandatory)][string]$StoveHost, [int]$CaptureInterface)

. "$PSScriptRoot/Trace-4HeatExchange.ps1"
Invoke-4HeatExchange -StoveHost $StoveHost -CaptureInterface $CaptureInterface `
    -Request '["SEC","1","A20199000000000000"]'
