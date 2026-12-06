# ocr_frames.ps1: read text boxes off image files with the OCR engine built into Windows (offline, free, no model call).
#   powershell -NoProfile -ExecutionPolicy Bypass -File ocr_frames.ps1 -List frames.txt -Out boxes.json [-Lang ar-SA]
# frames.txt: one image path per line (UTF-8). boxes.json: {"lang": .., "frames": [{"path": .., "lines": [{"text": .., "words": [{"text","x","y","w","h"}]}]}]}
param([Parameter(Mandatory = $true)][string]$List, [Parameter(Mandatory = $true)][string]$Out, [string]$Lang = "ar-SA")
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    $task.Result
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Lang))
if ($null -eq $engine) { Write-Error "no OCR engine for $Lang"; exit 3 }
$frames = New-Object System.Collections.ArrayList
foreach ($p in [System.IO.File]::ReadAllLines($List, [System.Text.Encoding]::UTF8)) {
    if (-not $p.Trim()) { continue }
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p.Trim())) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $lines = New-Object System.Collections.ArrayList
    foreach ($ln in $res.Lines) {
        $words = New-Object System.Collections.ArrayList
        foreach ($w in $ln.Words) {
            $r = $w.BoundingRect
            $null = $words.Add(@{ text = $w.Text; x = [math]::Round($r.X, 1); y = [math]::Round($r.Y, 1); w = [math]::Round($r.Width, 1); h = [math]::Round($r.Height, 1) })
        }
        $null = $lines.Add(@{ text = $ln.Text; words = @($words) })
    }
    $null = $frames.Add(@{ path = $p.Trim(); lines = @($lines) })
    $stream.Dispose()
}
$json = @{ lang = $Lang; frames = @($frames) } | ConvertTo-Json -Depth 8 -Compress
[System.IO.File]::WriteAllText($Out, $json, (New-Object System.Text.UTF8Encoding($false)))
