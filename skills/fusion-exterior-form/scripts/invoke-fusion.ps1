param(
    [ValidateSet('Tools','Run')][string]$Mode = 'Run',
    [string]$Plan,
    [string]$Output,
    [ValidateSet('Full','Shell','Gap','Overcut')][string]$Trial = 'Full',
    [ValidateRange(10,900)][int]$TimeoutSec=180
)

$ErrorActionPreference = 'Stop'
$endpoint = 'http://127.0.0.1:27182/mcp'
$headers = @{Accept='application/json, text/event-stream'}
function Send-Fusion($request) {
    $payload = $request | ConvertTo-Json -Depth 12 -Compress
    Invoke-WebRequest -Uri $endpoint -Method Post -ContentType 'application/json; charset=utf-8' `
        -Headers $headers -Body $payload -TimeoutSec $TimeoutSec
}
$init = Send-Fusion @{jsonrpc='2.0';id=1;method='initialize';params=@{
    protocolVersion='2024-11-05';capabilities=@{};clientInfo=@{name='FusionExteriorForm';version='1.0'}}}
if ($init.Headers['MCP-Session-Id']) { $headers['MCP-Session-Id']=$init.Headers['MCP-Session-Id'][0] }
$null=Send-Fusion @{jsonrpc='2.0';method='notifications/initialized'}
if ($Mode -eq 'Tools') {
    $response = Send-Fusion @{jsonrpc='2.0';id=2;method='tools/list'}
    $toolsList = ($response.Content | ConvertFrom-Json).result.tools
    $toolsList | ForEach-Object { $_.name }
    $toolsList | Where-Object { $_.name -match 'script|python|execute' -or $_.inputSchema.properties.PSObject.Properties.Name -contains 'script' } | ConvertTo-Json -Depth 15
    exit
}

if (-not $Plan -or -not $Output) { throw 'Plan and Output are required for Run.' }
$planPath = (Resolve-Path -LiteralPath $Plan).Path
$outPath = [IO.Path]::GetFullPath($Output)
if (Test-Path -LiteralPath $outPath) { throw "Use a new output directory: $outPath" }
$source = Join-Path $PSScriptRoot 'fusion_form.py'
$scriptPath = $source | ConvertTo-Json -Compress
$inputPath = $planPath | ConvertTo-Json -Compress
$targetPath = $outPath | ConvertTo-Json -Compress
$trialName = $Trial | ConvertTo-Json -Compress
$code = @"
import json
import runpy
def run(context):
    task = runpy.run_path($scriptPath)
    print(json.dumps(task['build']($inputPath, $targetPath, $trialName), ensure_ascii=True))
"@
$response = Send-Fusion @{jsonrpc='2.0';id=2;method='tools/call';params=@{
    name='fusion_mcp_execute';arguments=@{featureType='script';object=@{script=$code;readOnly=$false}}}}
$receipt = $response.Content | ConvertFrom-Json
if ($receipt.error -or $receipt.result.isError) { throw $response.Content }
$result = $receipt.result.content[0].text | ConvertFrom-Json
if (-not $result.success) { throw $result.message }
$result.message
$validated = $result.message | ConvertFrom-Json
$expected = if ($Trial -in @('Gap','Overcut')) { 'rejected' } else { 'pass' }
if ($validated.status -ne $expected) { throw "Expected $expected for $Trial. See $outPath/validation.json" }
