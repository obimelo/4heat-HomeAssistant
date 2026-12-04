[CmdletBinding()]
param([Parameter(Mandatory)][string]$StoveHost, [int]$CaptureInterface)

. "$PSScriptRoot/Trace-4HeatExchange.ps1"

function Get-4HeatReadingValue([string]$Token) {
    # SYEVO's first register digit specifies the value encoding.
    switch ($Token[1]) {
        '1' {
            $text = $Token.Substring(6).TrimStart('0')
            if ($text.Length -eq 0) { return '0' }
            return $text
        }
        '2' { $start = 13; $signIndex = $null; $divisor = 1 }
        '3' { $start = 13; $signIndex = 12; $divisor = 1 }
        '5' { $start = 11; $signIndex = 10; $divisor = 100 }
        '9' { $start = 11; $signIndex = 10; $divisor = 1 }
        default { return $Token.Substring(6) }
    }

    [long]$magnitude = 0
    if (-not [long]::TryParse($Token.Substring($start), [ref]$magnitude)) {
        return $Token.Substring(6)
    }
    if ($null -ne $signIndex -and $Token[$signIndex] -ne '0') {
        $magnitude = -$magnitude
    }
    if ($divisor -eq 1) { return $magnitude }
    return [decimal]$magnitude / $divisor
}

$raw = Invoke-4HeatExchange -StoveHost $StoveHost -CaptureInterface $CaptureInterface `
    -Request '["SEL","0"]' -PassThru
$fields = ConvertFrom-Json -InputObject $raw -ErrorAction Stop
if ($fields -isnot [array]) { $fields = @($fields) }
if ($fields[0] -notin ('SEL', 'SEC') -or $fields.Count -lt 2) {
    Write-Warning "The stove did not return a telemetry frame. Reply type: $($fields[0])."
    return
}

$names = @{
    '30001' = 'Stove state'
    '30002' = 'Stove error'
    '30005' = 'Exhaust temperature'
    '30006' = 'Room temperature'
    '30017' = 'Boiler water temperature'
    '30020' = 'Water pressure'
    '20199' = 'Boiler target'
    '20364' = 'Combustion power setting'
    '20365' = 'Minimum boiler target'
    '20366' = 'Maximum boiler target'
}

Write-Host "Reply type: $($fields[0]); reported count: $($fields[1]); returned fields: $($fields.Count - 2)"
$readings = for ($index = 2; $index -lt $fields.Count; $index++) {
    $token = [string]$fields[$index]
    $register = $null
    $marker = $null
    $name = $null
    $value = $token
    if ($token -cmatch '^([A-Z])([0-9]{5}).{12}$') {
        $marker = $Matches[1]
        $register = $Matches[2]
        $name = $names[$register]
        $value = Get-4HeatReadingValue $token
    }
    [pscustomobject]@{
        Index = $index - 1
        Register = $register
        Marker = $marker
        Value = $value
        Name = $name
        Raw = $token
    }
}
$readings | Format-Table -AutoSize -Wrap
if ($readings.Register -notcontains '30017') {
    Write-Host 'Boiler water temperature (30017) was not present in this reply.'
}
