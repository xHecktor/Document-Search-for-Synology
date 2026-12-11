# Offline functional checks: fake HttpMessageHandler, never a network listener or NAS.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot '../scripts/powershell/Compare-SynologySearch.ps1') -LibraryOnly
$fakeSource = @'
using System;
using System.Collections.Generic;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
public sealed class FakeSynologyHandler : HttpMessageHandler {
    public int CountDelay=150, SearchDelay=10, CountCalls=0, Active=0, MaxActive=0;
    public bool CountTimeout=false, Partial=false, Repeat=false, Redirect=false;
    public int ApiCode=0;
    public readonly List<Dictionary<string,string>> Requests=new List<Dictionary<string,string>>();
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token) {
        string form=await request.Content.ReadAsStringAsync();
        var values=new Dictionary<string,string>();
        foreach(string pair in form.Split('&')) {
            var parts=pair.Split(new char[]{'='},2);
            values[Uri.UnescapeDataString(parts[0].Replace("+"," "))]=Uri.UnescapeDataString(parts[1].Replace("+"," "));
        }
        lock(Requests) { Requests.Add(values); Active++; MaxActive=Math.Max(MaxActive,Active); }
        try {
            string body="";
            if (values["api"].EndsWith(".Indicate")) {
                Interlocked.Increment(ref CountCalls);
                await Task.Delay(CountDelay,token);
                if (CountTimeout) throw new TaskCanceledException();
                body="{\"success\":true,\"data\":{\"file\":3,\"document\":2,\"audio\":0,\"image\":0,\"video\":0}}";
            } else if(values["api"].EndsWith(".Search")) {
                await Task.Delay(SearchDelay,token);
                int offset=int.Parse(values["from"]);
                int start=Repeat?0:offset;
                int end=Math.Min(3,start+(start==0?2:1));
                var rows=new List<string>();
                for(int i=start;i<end;i++) rows.Add("{\"SYNOMDFSName\":\"PRIVATE"+i+".pdf\",\"SYNOMDSharePath\":\"/private/"+i+".pdf\",\"SYNOMDIsDir\":\""+(i==0?"y":"n")+"\"}");
                body="{\"success\":true,\"data\":{\"total\":5280,\"hits\":["+string.Join(",",rows)+"],\"has_error\":"+(Partial?"true":"false")+",\"unavail\":[]}}";
            } else if(values["method"]=="logout") {
                body="{\"success\":true}";
            } else body="{\"success\":true,\"data\":{\"sid\":\"PRIVATE-SID\"}}";
            if(ApiCode!=0) body="{\"success\":false,\"error\":{\"code\":"+ApiCode+"}}";
            var response=new HttpResponseMessage(Redirect?HttpStatusCode.Found:HttpStatusCode.OK);
            response.Content=new StringContent(body,Encoding.UTF8,"application/json");
            return response;
        } finally { lock(Requests) Active--; }
    }
}
'@
if ($PSVersionTable.PSVersion.Major -lt 6) {
    Add-Type -TypeDefinition $fakeSource -ReferencedAssemblies @('System.dll','System.Core.dll',[Net.Http.HttpClient].Assembly.Location)
} else { Add-Type -TypeDefinition $fakeSource }
function Assert-Test($Condition,[string]$Message) { if (-not $Condition) { throw $Message } }
$folder=Join-Path ([IO.Path]::GetTempPath()) ('sds-ps-tests-'+[guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($folder)
$endpoint=[uri]'https://nas.example.invalid/webapi/entry.cgi'
try {
    foreach ($scheduling in @('sequential','parallel')) {
        $handler=[FakeSynologyHandler]::new()
        $client=[Net.Http.HttpClient]::new($handler)
        $report=[ordered]@{runs=[Collections.Generic.List[object]]::new();passed=$false}
        $context=@{Clock=[Diagnostics.Stopwatch]::StartNew();MaxSeconds=10;MaxPages=10;MaxHits=100;CancelFile=$null}
        $path=Join-Path $folder ($scheduling+'.json')
        $query=Get-ProbeQuery 'Urlaub & Ueberweisung' 'all' 'pdf'
        $result=Invoke-ProbeMode $client $client $endpoint 'PRIVATE-SID' $query $scheduling $context $report $path
        Assert-Test $result.Row.verified ('Mode did not verify: '+$scheduling+' '+(ConvertTo-Json $result.Row -Depth 8))
        Assert-Test ($result.Row.returned -eq 3 -and $result.Row.files -eq 2 -and $result.Row.folders -eq 1) 'Wrong delivered counts'
        Assert-Test ($result.Row.technical_totals[0] -eq 5280) 'Technical count was altered'
        Assert-Test ($handler.MaxActive -eq $(if ($scheduling -eq 'parallel') {2} else {1})) 'Concurrency does not match selected mode'
        $searches=@($handler.Requests | Where-Object {$_['api'] -like '*.Search'})
        $count=@($handler.Requests | Where-Object {$_['api'] -like '*.Indicate'})[0]
        Assert-Test (($searches | ForEach-Object {$_['from']}) -join ',' -eq '0,2,3,3') 'Wrong end probes'
        Assert-Test (@($searches | ForEach-Object {$_['query_id']} | Select-Object -Unique).Count -eq 1) 'Query ID changed'
        Assert-Test ($count['criteria_list'] -eq $searches[0]['criteria_list']) 'Count criteria differ'
        Assert-Test ($count['search_weight_list'] -eq $searches[0]['search_weight_list']) 'Count weights differ'
        Assert-Test (@(($count['criteria_list']|ConvertFrom-Json)).Count -eq 1) 'PDF criterion not sent as array'
        $raw=[IO.File]::ReadAllText($path)
        Assert-Test ($raw -notmatch 'PRIVATE|/private|Urlaub|Ueberweisung') 'Private data leaked to report'
        $client.Dispose()
    }
    foreach ($variant in @('timeout','partial','repeat','limit','cancel','deadline')) {
        $handler=[FakeSynologyHandler]::new();$handler.CountDelay=1
        $handler.CountTimeout=$variant -eq 'timeout';$handler.Partial=$variant -eq 'partial';$handler.Repeat=$variant -eq 'repeat'
        $client=[Net.Http.HttpClient]::new($handler)
        $cancel=Join-Path $folder 'cancel.signal'
        if ($variant -eq 'cancel') { [IO.File]::WriteAllText($cancel,'') }
        $report=[ordered]@{runs=[Collections.Generic.List[object]]::new();passed=$false}
        $context=@{Clock=[Diagnostics.Stopwatch]::StartNew();MaxSeconds=10;MaxPages=$(if ($variant -eq 'limit') {1} else {10});MaxHits=100;CancelFile=$cancel}
        if ($variant -eq 'deadline') { $context.MaxSeconds=0 }
        $result=Invoke-ProbeMode $client $client $endpoint 'PRIVATE-SID' (Get-ProbeQuery 'test' 'all' '') 'parallel' $context $report (Join-Path $folder ($variant+'.json'))
        Assert-Test (-not $result.Row.verified) ('Incomplete '+$variant+' incorrectly verified')
        if ($variant -eq 'timeout') {
            Assert-Test ($handler.CountCalls -eq 2 -and $result.Row.returned -eq 3 -and $result.Row.observed_end) 'Count timeout affected search or retried without bound'
            Assert-Test (@($result.Row.errors | Where-Object {$_.kind -eq 'timeout'}).Count -ge 1) 'Timeout not classified'
        }
        if ($variant -eq 'partial') { Assert-Test ($result.Row.returned -eq 2) 'Partial delivered rows lost' }
        if ($variant -in @('cancel','deadline')) { Assert-Test ($handler.Requests.Count -eq 0) 'Request made after cancellation/deadline' }
        if (Test-Path $cancel) { Remove-Item -LiteralPath $cancel }
        $client.Dispose()
    }
    # A fast count must not inherit the time spent waiting for later Search pages.
    $handler=[FakeSynologyHandler]::new();$handler.CountDelay=1;$handler.SearchDelay=50
    $client=[Net.Http.HttpClient]::new($handler)
    $report=[ordered]@{runs=[Collections.Generic.List[object]]::new();passed=$false}
    $context=@{Clock=[Diagnostics.Stopwatch]::StartNew();MaxSeconds=10;MaxPages=10;MaxHits=100;CancelFile=$null}
    $result=Invoke-ProbeMode $client $client $endpoint 'PRIVATE-SID' (Get-ProbeQuery 'test' 'name' '') 'parallel' $context $report (Join-Path $folder 'timing.json')
    Assert-Test ($result.Row.indicate_ms -lt $result.Row.pagination_wall_ms) 'Count timing includes unrelated pagination wait'
    $client.Dispose()
    # Redirects and API errors must be safe and are never blindly retried.
    foreach ($variant in @('redirect','session')) {
        $handler=[FakeSynologyHandler]::new();$handler.Redirect=$variant -eq 'redirect';$handler.ApiCode=if($variant -eq 'session'){119}else{0}
        $client=[Net.Http.HttpClient]::new($handler)
        $op=Start-ProbeOperation $client $endpoint @{api='SYNO.API.Auth';method='login';passwd='PRIVATE-EXAMPLE-PASSWORD'}
        $context=@{Clock=[Diagnostics.Stopwatch]::StartNew();MaxSeconds=10;CancelFile=$null}
        $caught=$null
        try { $null=Get-ProbeData (Wait-ProbeOperation $op $context) } catch { $caught=Get-ProbeError $_ }
        Assert-Test ($null -ne $caught -and $caught.kind -eq $(if($variant -eq 'session'){'session_expired'}else{'redirect'})) 'Unsafe or misclassified failure'
        Assert-Test ($handler.Requests.Count -eq 1) 'Unsafe repeated auth or redirect'
        $client.Dispose()
    }
    $handler=[FakeSynologyHandler]::new();$client=[Net.Http.HttpClient]::new($handler)
    $op=Start-ProbeOperation $client $endpoint @{api='SYNO.API.Auth';method='logout'}
    $context=@{Clock=[Diagnostics.Stopwatch]::StartNew();MaxSeconds=10;CancelFile=$null}
    $null=Get-ProbeData (Wait-ProbeOperation $op $context) -AllowNoData
    $client.Dispose()
    Write-Output 'Standalone PowerShell checks passed: scheduling, counts, end probes, criteria, timing, errors, cancellation, limits, logout, privacy; no NAS accessed.'
} finally { Remove-Item -LiteralPath $folder -Recurse -Force }

# Full entry point with protected prompt stubs and fake transport: login once,
# two measured modes, own logout, no device registration or plaintext export.
$folder=Join-Path ([IO.Path]::GetTempPath()) ('sds-ps-auth-'+[guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($folder)
$script:EntryHandler=[FakeSynologyHandler]::new()
$oldClient=(Get-Item Function:New-ProbeClient).ScriptBlock
try {
    function New-ProbeClient([int]$Seconds) { return [Net.Http.HttpClient]::new($script:EntryHandler,$false) }
    function Get-Credential { param($UserName,$Message) return [pscredential]::new('TEST-USER',(ConvertTo-SecureString 'PRIVATE-EXAMPLE-PASSWORD' -AsPlainText -Force)) }
    function Read-Host { param($Prompt,[switch]$AsSecureString) if (-not $AsSecureString) { throw 'OTP was not requested as SecureString' }; return ConvertTo-SecureString '123456' -AsPlainText -Force }
    $DsmUrl='https://nas.example.invalid';$Username='synthetic';$Keyword=('Urlaub '+[char]0xFC+' & + #');$Mode='both';$First='parallel'
    $ReportPath=Join-Path $folder 'complete.json'
    Invoke-SynologyComparison | Out-Null
    $data=Get-Content -LiteralPath $ReportPath -Raw | ConvertFrom-Json
    Assert-Test ($data.passed -and $data.logout_confirmed) ('Full entry point failed: '+(ConvertTo-Json $data -Depth 12))
    Assert-Test ($data.runs[0].scheduling -eq 'parallel') 'Reverse-order choice ignored'
    $auth=@($script:EntryHandler.Requests | Where-Object {$_['api'] -eq 'SYNO.API.Auth'})
    Assert-Test ($auth.Count -eq 2 -and $auth[0]['method'] -eq 'login' -and $auth[1]['method'] -eq 'logout') 'Authentication repeated or own logout missing'
    Assert-Test (-not $auth[0].ContainsKey('enable_device_token')) 'Device trust registered without permission'
    Assert-Test ($auth[0]['otp_code'] -eq '123456') 'Secure OTP not transmitted'
    $searches=@($script:EntryHandler.Requests | Where-Object {$_['api'] -like '*.Search'})
    Assert-Test (($searches[0]['keyword'] | ConvertFrom-Json) -ceq $Keyword) 'UTF-8/special-character form encoding changed'
    Assert-Test ((Get-Content $ReportPath -Raw) -notmatch 'PRIVATE|123456|TEST-USER|example.invalid') 'Entry point exported private data'
    Write-Output 'Standalone protected-login entry point passed; all requests simulated.'
} finally {
    Set-Item Function:New-ProbeClient $oldClient
    Remove-Item Function:Get-Credential
    Remove-Item Function:Read-Host
    $script:EntryHandler.Dispose()
    Remove-Item -LiteralPath $folder -Recurse -Force
}
