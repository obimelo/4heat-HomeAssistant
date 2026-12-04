[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param(
    [Parameter(Mandatory)][string]$StoveHost,
    [Parameter(Mandatory)][ValidateSet('Auto', 'P1', 'P2', 'P3', 'P4', 'P5')][string]$Level,
    [int]$CaptureInterface
)

$power = if ($Level -eq 'Auto') { 6 } else { [int]$Level.Substring(1) }
if ($PSCmdlet.ShouldProcess($StoveHost, "Set combustion power to $Level")) {
    . "$PSScriptRoot/Trace-4HeatExchange.ps1"
    Invoke-4HeatExchange -StoveHost $StoveHost -CaptureInterface $CaptureInterface -TimeoutMs 7000 `
        -Request ('["SEC","1","B20364{0:D12}"]' -f $power)
}
