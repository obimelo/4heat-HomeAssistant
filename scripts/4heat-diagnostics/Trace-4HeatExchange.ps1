function Show-4HeatTcpTrace {
    param([object[]]$Packets, [int]$LocalPort, [string]$StoveAddress)

    $peer = @($Packets | Where-Object {
        $_.'ip.src' -eq $StoveAddress -and $_.'tcp.dstport' -eq $LocalPort
    })
    $synAck = $peer | Where-Object {
        $_.'tcp.flags.syn' -eq '1' -and $_.'tcp.flags.ack' -eq '1'
    } | Select-Object -First 1
    if ($synAck) {
        Write-Host "Connect acknowledgment: stove SYN/ACK at $($synAck.'frame.time_relative') s."
    } else {
        Write-Host 'Connect acknowledgment: no stove SYN/ACK captured.'
    }

    $fin = $Packets | Where-Object {
        $_.'tcp.srcport' -eq $LocalPort -and $_.'tcp.flags.fin' -eq '1'
    } | Select-Object -First 1
    $finAck = $null
    if ($fin) {
        $ackNumber = ([long]$fin.'tcp.seq_raw' + [long]$fin.'tcp.len' + 1) % 4294967296
        $finAck = $peer | Where-Object {
            [long]$_.'frame.number' -gt [long]$fin.'frame.number' -and
            $_.'tcp.flags.ack' -eq '1' -and [long]$_.'tcp.ack_raw' -eq $ackNumber
        } | Select-Object -First 1
    }
    if ($finAck) {
        Write-Host "Disconnect acknowledgment: stove ACK of our FIN at $($finAck.'frame.time_relative') s."
    } elseif ($fin) {
        Write-Host 'Disconnect acknowledgment: our FIN was captured, but no matching stove ACK was captured.'
    } else {
        Write-Host 'Disconnect acknowledgment: no outbound FIN captured.'
    }

    Write-Host 'Packet timeline (TCP flags: 0x02 SYN, 0x10 ACK, 0x01 FIN, 0x04 RST; flags can combine):'
    foreach ($packet in $Packets) {
        $direction = if ($packet.'tcp.srcport' -eq $LocalPort) { 'PC -> stove' } else { 'stove -> PC' }
        Write-Host ("  {0} s  {1}  flags={2}  payload={3} bytes" -f
            $packet.'frame.time_relative', $direction, $packet.'tcp.flags', $packet.'tcp.len')
    }
}

function Invoke-4HeatExchange {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$StoveHost,
        [Parameter(Mandatory)][string]$Request,
        [int]$TimeoutMs = 4500,
        [ValidateRange(0, 9999)][int]$CaptureInterface,
        [switch]$PassThru
    )

    function Write-TraceStep([string]$Message) {
        $now = $clock.Elapsed.TotalMilliseconds
        $timestamp = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
        Write-Host ('{0} [{1,9:F1} ms +{2,7:F1} ms] {3}' -f
            $timestamp, $now, ($now - $timing.Last), $Message)
        $timing.Last = $now
    }

    function Get-RemainingTime {
        $remaining = $TimeoutMs - $clock.Elapsed.TotalMilliseconds
        if ($remaining -le 0) { throw "The $TimeoutMs ms exchange deadline expired." }
        [int][Math]::Ceiling($remaining)
    }

    $address = [Net.Dns]::GetHostAddresses($StoveHost) | Where-Object {
        $_.AddressFamily -eq [Net.Sockets.AddressFamily]::InterNetwork
    } | Select-Object -First 1
    if (-not $address) { throw "No IPv4 address found for $StoveHost." }
    $stoveAddress = $address.IPAddressToString

    $client = [Net.Sockets.TcpClient]::new([Net.Sockets.AddressFamily]::InterNetwork)
    $reply = [IO.MemoryStream]::new()
    $clock = [Diagnostics.Stopwatch]::new()
    $timing = @{ Last = 0.0 }
    $capture = $null
    $captureFile = $null
    $captureLog = $null
    $connected = $false
    try {
        if ($CaptureInterface) {
            $tshark = (Get-Command tshark.exe -CommandType Application -ErrorAction SilentlyContinue).Source
            if (-not $tshark) { $tshark = Join-Path $env:ProgramFiles 'Wireshark\tshark.exe' }
            if (-not (Test-Path -LiteralPath $tshark)) {
                throw 'Install Wireshark with Npcap to use -CaptureInterface.'
            }
            $client.Client.Bind([Net.IPEndPoint]::new([Net.IPAddress]::Any, 0))
            $localPort = $client.Client.LocalEndPoint.Port
            $captureFile = Join-Path ([IO.Path]::GetTempPath()) "4heat-$([guid]::NewGuid()).pcapng"
            $captureLog = "$captureFile.log"
            $duration = [int][Math]::Ceiling($TimeoutMs / 1000) + 5
            $filter = "host $stoveAddress and tcp port 80 and tcp port $localPort"
            $arguments = "-n -p -i $CaptureInterface -f `"$filter`" -a duration:$duration -w `"$captureFile`""
            $capture = Start-Process -FilePath $tshark -ArgumentList $arguments -PassThru `
                -WindowStyle Hidden -RedirectStandardError $captureLog -ErrorAction Stop
            $captureStartup = [Diagnostics.Stopwatch]::StartNew()
            while (-not $capture.HasExited -and $captureStartup.ElapsedMilliseconds -lt 4000) {
                $file = Get-Item -LiteralPath $captureFile -ErrorAction SilentlyContinue
                if ($file -and $file.Length -gt 0) { break }
                Start-Sleep -Milliseconds 50
            }
            if ($capture.HasExited -or -not $file -or $file.Length -eq 0) {
                $details = Get-Content -LiteralPath $captureLog -Raw -ErrorAction SilentlyContinue
                throw "TCP capture did not start. Check the Wireshark interface number and Npcap permissions. $details"
            }
        }

        $clock.Start()
        Write-TraceStep "Connect: TcpClient.BeginConnect($stoveAddress, 80)"
        $connection = $client.BeginConnect($address, 80, $null, $null)
        $waitHandle = $connection.AsyncWaitHandle
        try {
            if (-not $waitHandle.WaitOne((Get-RemainingTime))) { throw 'TCP connect timed out.' }
            $client.EndConnect($connection)
        } finally {
            $waitHandle.Close()
        }
        $connected = $true
        Write-TraceStep 'Connect acknowledgment: Windows reports the TCP handshake completed.'

        Start-Sleep -Milliseconds 500
        $stream = $client.GetStream()
        $stream.WriteTimeout = Get-RemainingTime
        $bytes = [Text.Encoding]::ASCII.GetBytes($Request)
        Write-TraceStep "Send ($($bytes.Length) bytes): $Request"
        $stream.Write($bytes, 0, $bytes.Length)

        $buffer = [byte[]]::new(1024)
        while ($reply.Length -lt 10000) {
            $stream.ReadTimeout = Get-RemainingTime
            $count = $stream.Read($buffer, 0, [int][Math]::Min($buffer.Length, 10000 - $reply.Length))
            if ($count -eq 0) { throw 'The stove closed the connection before sending a complete reply.' }
            $reply.Write($buffer, 0, $count)
            $response = [Text.Encoding]::UTF8.GetString($reply.ToArray())
            if ($response.TrimEnd().EndsWith(']')) {
                Write-TraceStep "Response ($($reply.Length) bytes): $response"
                if ($PassThru) { $response }
                return
            }
        }
        throw 'The 10,000-byte reply limit was reached before the reply was complete.'
    } catch {
        if ($clock.IsRunning) {
            $partial = [Text.Encoding]::UTF8.GetString($reply.ToArray())
            Write-TraceStep "Response incomplete ($($reply.Length) bytes): $partial"
            Write-TraceStep "Failure: $($_.Exception.GetBaseException().Message)"
        }
        throw
    } finally {
        try {
            if ($connected) {
                Write-TraceStep 'Disconnect: Socket.Shutdown(Send)'
                try {
                    $client.Client.Shutdown([Net.Sockets.SocketShutdown]::Send)
                } catch {
                    Write-TraceStep "Shutdown reported: $($_.Exception.GetBaseException().Message)"
                }
            }
        } finally {
            $client.Dispose()
            $reply.Dispose()
            if ($clock.IsRunning) { Write-TraceStep 'Disconnect: TcpClient.Dispose() completed.' }
        }

        if ($capture) {
            try {
                if (-not $capture.WaitForExit(($duration + 2) * 1000)) { $capture.Kill(); $capture.WaitForExit() }
                if ((Test-Path -LiteralPath $captureFile) -and $clock.IsRunning) {
                    $rows = & $tshark -n -r $captureFile -T fields -E header=y -E separator=/t `
                        -e frame.number -e frame.time_relative -e ip.src -e tcp.srcport -e tcp.dstport `
                        -e tcp.flags -e tcp.flags.syn -e tcp.flags.fin -e tcp.flags.ack `
                        -e tcp.seq_raw -e tcp.ack_raw -e tcp.len
                    if ($LASTEXITCODE -eq 0) {
                        $packets = @($rows | ConvertFrom-Csv -Delimiter "`t")
                        Show-4HeatTcpTrace -Packets $packets -LocalPort $localPort -StoveAddress $stoveAddress
                    } else {
                        Write-Host 'Disconnect acknowledgment: capture could not be decoded.'
                    }
                }
            } finally {
                $capture.Dispose()
                Remove-Item -LiteralPath $captureFile, $captureLog -ErrorAction SilentlyContinue
            }
        } elseif ($clock.IsRunning) {
            Write-Host 'Disconnect acknowledgment: not observable without packet capture. Use -CaptureInterface.'
        }
    }
}
