[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param([Parameter(Mandatory)][string]$StoveHost, [int]$CaptureInterface)

if ($PSCmdlet.ShouldProcess($StoveHost, 'Clear stove error')) {
    . "$PSScriptRoot/Trace-4HeatExchange.ps1"
    Invoke-4HeatExchange -StoveHost $StoveHost -CaptureInterface $CaptureInterface -TimeoutMs 7000 `
        -Request '["SEC","1","J30255000000000001"]'
}
