# 4Heat PowerShell diagnostics

These are one-shot local tests for the verified SYEVO `SYEVO0000562` profile.
Run them from a PC that can reach the module on TCP port 80. For an isolated
test, pause 4Heat polling in Home Assistant and close the Android app first.

From the repository folder, substitute the stove's IP:

```powershell
cd scripts/4heat-diagnostics
$stove = '192.168.1.101'
.\Read-BoilerWater.ps1 -StoveHost $stove
.\Read-StoveState.ps1 -StoveHost $stove
```

For a one-off bulk diagnostic, run `.\Read-AllSensors.ps1 -StoveHost $stove`.
It sends `["SEL","0"]` once and lists every returned field, including its
decoded value and raw token. This does not change Home Assistant's polling.

If Windows PowerShell blocks locally created scripts, you can enable them
for this window only with `Set-ExecutionPolicy -Scope Process RemoteSigned`
where your machine policy permits it.

Each script sends one request over a new connection, waits 500 ms after
connecting before sending, prints the raw reply or failure, then shuts down
and disposes the socket. The exchange deadline is 4.5 seconds for reads and
7 seconds for controls. Logs show UTC timestamps, milliseconds since the
start of the exchange, and milliseconds since the previous step. Compare the
UTC `Send` timestamps to see the gap between separate script runs.

## Capture the stove's actual TCP acknowledgments

Install Wireshark with Npcap and list the interfaces:

```powershell
& "$env:ProgramFiles\Wireshark\tshark.exe" -D
```

Pass the number of the Ethernet or Wi-Fi interface that routes to the stove:

```powershell
.\Read-BoilerWater.ps1 -StoveHost $stove -CaptureInterface 3
```

The capture is filtered to the stove IP, TCP port 80, and this invocation's
local port. After the socket closes, the script prints the packet timeline
and identifies the stove's SYN/ACK and any ACK of our FIN. If either is
absent from the capture, it says so. Without packet capture, the Windows
connect result and local close are visible, but the individual ACK packets
are not. A TCP ACK is separate from the stove's application reply.

## Scripts

| Read | Script |
|---|---|
| All readings in one `SEL` reply | `Read-AllSensors.ps1` |
| Stove state | `Read-StoveState.ps1` |
| Stove error | `Read-StoveError.ps1` |
| Boiler water temperature | `Read-BoilerWater.ps1` |
| Exhaust temperature | `Read-ExhaustTemperature.ps1` |
| Water pressure | `Read-WaterPressure.ps1` |
| Combustion power setting | `Read-CombustionPower.ps1` |
| Boiler target | `Read-BoilerTarget.ps1` |
| Minimum boiler target | `Read-BoilerTargetMinimum.ps1` |
| Maximum boiler target | `Read-BoilerTargetMaximum.ps1` |

| Control | Script |
|---|---|
| Start stove | `Start-Stove.ps1` |
| Stop stove | `Stop-Stove.ps1` |
| Clear error | `Clear-StoveError.ps1` |
| Set boiler target | `Set-BoilerTarget.ps1 -TemperatureC 70` |
| Set combustion power | `Set-CombustionPower.ps1 -Level Auto` (or `P1` through `P5`) |

The control scripts ask for confirmation before opening a connection and
support `-WhatIf`. They send real commands when confirmed. For boiler target
changes, choose a value within the limits reported by your stove. Run the
matching read separately to check whether the setting actually changed.
