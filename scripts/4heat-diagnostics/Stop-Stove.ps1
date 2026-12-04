[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param([Parameter(Mandatory)][string]$StoveHost, [int]$CaptureInterface)

if ($PSCmdlet.ShouldProcess($StoveHost, 'Stop stove')) {
    . "$PSScriptRoot/Trace-4HeatExchange.ps1"
    Invoke-4HeatExchange -StoveHost $StoveHost -CaptureInterface $CaptureInterface -TimeoutMs 7000 `
        -Request '["SEC","1","J30254000000000001"]'
}
