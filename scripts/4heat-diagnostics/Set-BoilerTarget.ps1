[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param(
    [Parameter(Mandatory)][string]$StoveHost,
    [Parameter(Mandatory)][ValidatePattern('^[0-9]{2}$')][string]$TemperatureC,
    [int]$CaptureInterface
)

$target = [int]$TemperatureC
if ($target -lt 60 -or $target -gt 80) { throw 'Enter a whole-degree target between 60 and 80 C.' }
if ($PSCmdlet.ShouldProcess($StoveHost, "Set boiler target to $target C")) {
    . "$PSScriptRoot/Trace-4HeatExchange.ps1"
    Invoke-4HeatExchange -StoveHost $StoveHost -CaptureInterface $CaptureInterface -TimeoutMs 7000 `
        -Request ('["SEC","1","B20199{0:D12}"]' -f $target)
}
