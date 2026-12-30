# Called by simulate.py from the 32-bit PowerShell. Opens the circuit (a copy) in its own Multisim, asks for Multisim's
# picture and netlist report, and runs the sheet for a moment so that Multisim makes its SPICE netlist (net.cir). A
# second, clean Multisim then runs the command file on that netlist. Writes result.json.
param([string]$Circuit, [string]$Commands, [string]$Folder)
$ErrorActionPreference = 'Stop'
$r = @{ version = $null; picture = $null; netlist = $null; errors = @() }
$script:app = $null; $script:c = $null
function InFolder($name) { Join-Path $Folder $name }
function Fail($what, $e) {
    $m = $what + ': ' + $e.Exception.GetBaseException().Message
    foreach ($o in $script:c, $script:app) { try { if ($o -and $o.LastErrorMessage) { $m += ' (' + $o.LastErrorMessage + ')'; break } } catch { } }
    $r.errors += $m
}
function Open {
    try { $script:app = New-Object -ComObject MultisimInterface.MultisimApp }
    catch { throw 'Multisim is not installed on this PC, or its automation interface is not registered' }
    $before = @(Get-Process multisim -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
    $script:app.Connect()
    @(Get-Process multisim -ErrorAction SilentlyContinue | ForEach-Object { $_.Id } | Where-Object { $before -notcontains $_ }) |
        Set-Content -LiteralPath (InFolder 'multisim.pid')                                        # simulate.py closes it if we hang
    $r.version = $script:app.VersionInfo
    $script:c = $script:app.OpenFile($Circuit)
}
function Close { if ($script:app) { try { $script:app.Disconnect() } catch { Fail 'closing' $_ }; $script:app = $null; $script:c = $null } }
function WaitStopped { while ([int]$script:c.SimulationState -ne 0) { Start-Sleep -Milliseconds 50 } }     # simulate.py holds the time limit
function Command($file, $log) {                                       # returns at once: done when the last line, an echo, is in the log
    $script:c.DoCommandLine($file, $log)
    $idle = 0                                                         # 5 s without work and without that line = it gave up
    while ($idle -lt 100) {
        try { if ([IO.File]::ReadAllText($log).Contains('multisim-copilot-done')) { break } } catch { }     # locked while Multisim works
        if ([int]$script:c.SimulationState -eq 0) { $idle++ } else { $idle = 0 }
        Start-Sleep -Milliseconds 50
    }
    WaitStopped
}
try {
    Open
    try { $r.picture = InFolder 'sheet.png'; [void]$script:c.GetCircuitImage(0, $r.picture) } catch { $r.picture = $null; Fail 'picture' $_ }
    try { $r.netlist = [string]$script:c.ReportNetlist($true, 0, [Type]::Missing) } catch { Fail 'netlist report' $_ }
    try { $script:c.RunSimulation(0.001, $false); WaitStopped } catch { Fail 'Multisim run' $_ }
    [IO.File]::WriteAllText((InFolder 'list.cir'), "listing`r`necho multisim-copilot-done`r`n")
    Command (InFolder 'list.cir') (InFolder 'list.log')
    Close
    $last = $null; $net = @('* circuit')                              # '  15 : rR1 0 2 1000', every line twice
    foreach ($l in [IO.File]::ReadAllLines((InFolder 'list.log'))) { if ($l -ne $last -and $l -match '^\s*\d+ : (.*)$') { $net += $Matches[1] }; $last = $l }
    if ($net.Count -lt 2) { throw 'Multisim made no netlist of this file' }
    [IO.File]::WriteAllLines((InFolder 'net.cir'), [string[]]$net)
    Open
    Command $Commands (InFolder 'run.log')
}
catch { Fail 'Multisim' $_ }
finally {
    Close
    [IO.File]::WriteAllText((InFolder 'result.json'), ($r | ConvertTo-Json -Depth 4))
}
