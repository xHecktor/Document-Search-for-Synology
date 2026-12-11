#requires -Version 5.1
<# Standalone, read-only Search/Indicate comparison. No Python or installed app required. #>
[CmdletBinding()]
param(
    [string]$DsmUrl,
    [string]$Username,
    [ValidateLength(1,1024)][string]$Keyword = 'Urlaub',
    [ValidateSet('all','name','content')][string]$SearchMode = 'all',
    [ValidatePattern('^(|[a-zA-Z0-9]{1,20})$')][string]$Extension = '',
    [ValidateSet('both','sequential','parallel')][string]$Mode = 'both',
    [ValidateSet('sequential','parallel')][string]$First = 'sequential',
    [ValidateRange(1,30)][int]$SearchTimeout = 30,
    [ValidateRange(1,120)][int]$CountTimeout = 60,
    [ValidateRange(1,1800)][int]$MaxSeconds = 600,
    [ValidateRange(1,1000)][int]$MaxPages = 200,
    [ValidateRange(1,100000)][int]$MaxHits = 10000,
    [string]$ReportPath = (Join-Path ([IO.Path]::GetTempPath()) ('Synology-Suchvergleich-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'.json')),
    [string]$CancelFile,
    [switch]$WithoutOtp,
    [switch]$LibraryOnly
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Add-Type -AssemblyName System.Net.Http
if (-not ('SynologySearchProbe.Operation' -as [type])) {
    $transportSource = @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Net.Http;
using System.Security.Authentication;
using System.Threading;
using System.Threading.Tasks;
namespace SynologySearchProbe {
    public sealed class Attempt {
        public string Kind; public int HttpStatus; public long ElapsedMs;
    }
    public sealed class Reply {
        public string Kind; public int HttpStatus; public byte[] Body;
        public Attempt[] Attempts;
    }
    public sealed class Operation {
        private readonly CancellationTokenSource cancellation = new CancellationTokenSource();
        public readonly Stopwatch Clock = Stopwatch.StartNew();
        public readonly Task<Reply> Task;
        public void Cancel() { cancellation.Cancel(); }
        public Operation(HttpClient client, Uri endpoint, Dictionary<string,string> values, int retries) {
            Task = Run(client, endpoint, values, retries);
        }
        private async Task<Reply> Run(HttpClient client, Uri endpoint, Dictionary<string,string> values, int retries) {
            var attempts = new List<Attempt>();
            Reply reply = new Reply();
            try {
                for (int i=0; i<=retries; i++) {
                    var timer = Stopwatch.StartNew();
                    var attempt = new Attempt();
                    byte[] body = null;
                    if (cancellation.IsCancellationRequested) { reply.Kind="cancelled"; break; }
                    try {
                        using (var request = new HttpRequestMessage(HttpMethod.Post, endpoint)) {
                            request.Content = new FormUrlEncodedContent(values);
                            request.Headers.Accept.ParseAdd("application/json");
                            using (var response = await client.SendAsync(request, HttpCompletionOption.ResponseContentRead, cancellation.Token).ConfigureAwait(false)) {
                                attempt.HttpStatus = (int)response.StatusCode;
                                attempt.Kind = response.IsSuccessStatusCode ? "ok" :
                                    (attempt.HttpStatus>=300 && attempt.HttpStatus<400 ? "redirect" : "http");
                                if (attempt.Kind == "ok") body = await response.Content.ReadAsByteArrayAsync().ConfigureAwait(false);
                            }
                        }
                    } catch (OperationCanceledException) {
                        attempt.Kind = cancellation.IsCancellationRequested ? "cancelled" : "timeout";
                    } catch (HttpRequestException error) {
                        attempt.Kind = "network";
                        for (Exception inner=error; inner!=null; inner=inner.InnerException) {
                            if (inner is AuthenticationException) attempt.Kind="tls";
                            var web = inner as System.Net.WebException;
                            if (web != null && (web.Status==System.Net.WebExceptionStatus.TrustFailure || web.Status==System.Net.WebExceptionStatus.SecureChannelFailure)) attempt.Kind="tls";
                        }
                    } catch (Exception) { attempt.Kind="transport_error"; }
                    timer.Stop(); attempt.ElapsedMs=timer.ElapsedMilliseconds; attempts.Add(attempt);
                    reply.Kind=attempt.Kind; reply.HttpStatus=attempt.HttpStatus; reply.Body=body;
                    bool transient = attempt.Kind=="timeout" || attempt.Kind=="network" ||
                        (attempt.Kind=="http" && (attempt.HttpStatus==502 || attempt.HttpStatus==503 || attempt.HttpStatus==504));
                    if (!transient || i==retries) break;
                    await System.Threading.Tasks.Task.Delay(250).ConfigureAwait(false);
                }
                reply.Attempts=attempts.ToArray();
                return reply;
            } finally { Clock.Stop(); }
        }
    }
}
'@
    if ($PSVersionTable.PSVersion.Major -lt 6) {
        Add-Type -TypeDefinition $transportSource -ReferencedAssemblies @('System.dll','System.Core.dll',[Net.Http.HttpClient].Assembly.Location)
    } else { Add-Type -TypeDefinition $transportSource }
}

function Throw-ProbeError([string]$Kind, $Code = $null) {
    $failure = [Exception]::new('Synology test: '+$Kind)
    $failure.Data['SafeKind'] = $Kind
    if ($null -ne $Code) { $failure.Data['SafeCode'] = $Code }
    throw $failure
}
function Get-ProbeError($Record) {
    $errorObject = $Record.Exception
    while ($null -ne $errorObject) {
        if ($errorObject.Data.Contains('SafeKind')) {
            return [ordered]@{kind=[string]$errorObject.Data['SafeKind'];code=$errorObject.Data['SafeCode']}
        }
        $errorObject = $errorObject.InnerException
    }
    return [ordered]@{kind='script_error';code=$null}
}
function Get-Field($Object, [string]$Name, $Default = $null) {
    if ($null -eq $Object) { return ,$Default }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return ,$Default }
    return ,$property.Value
}
function Assert-Continue($Context) {
    if ($Context.CancelFile -and (Test-Path -LiteralPath $Context.CancelFile)) { Throw-ProbeError 'cancelled' }
    if ($Context.Clock.Elapsed.TotalSeconds -ge $Context.MaxSeconds) { Throw-ProbeError 'time_limit' }
}
function New-ProbeClient([int]$Seconds) {
    $handler = [Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect = $false
    $client = [Net.Http.HttpClient]::new($handler)
    $client.Timeout = [TimeSpan]::FromSeconds($Seconds)
    $client.MaxResponseContentBufferSize = 4MB
    return $client
}
function Start-ProbeOperation($Client, [uri]$Endpoint, [hashtable]$Values, [int]$Retries = 0) {
    $form = [Collections.Generic.Dictionary[string,string]]::new()
    foreach ($key in $Values.Keys) { $form.Add([string]$key,[string]$Values[$key]) }
    return [SynologySearchProbe.Operation]::new($Client,$Endpoint,$form,$Retries)
}
function Wait-ProbeOperation($Operation, $Context) {
    try {
        while (-not $Operation.Task.IsCompleted) {
            Assert-Continue $Context
            Start-Sleep -Milliseconds 50
        }
        Assert-Continue $Context
        return $Operation.Task.GetAwaiter().GetResult()
    } catch { $Operation.Cancel(); throw }
}
function Get-ProbeData($Reply, [switch]$AllowNoData) {
    if ($Reply.Kind -ne 'ok') { Throw-ProbeError $Reply.Kind $Reply.HttpStatus }
    try {
        $text = [Text.UTF8Encoding]::new($false,$true).GetString($Reply.Body)
        $decoded = ConvertFrom-Json -InputObject $text
    } catch { Throw-ProbeError 'protocol' }
    $success = Get-Field $decoded 'success'
    if ($success -isnot [bool]) { Throw-ProbeError 'protocol' }
    if (-not $success) {
        $code = Get-Field (Get-Field $decoded 'error') 'code'
        if ($code -isnot [int] -and $code -isnot [long]) { Throw-ProbeError 'protocol' }
        $kind = if ($code -in @(106,107,119)) { 'session_expired' } else { 'api' }
        Throw-ProbeError $kind $code
    }
    $data = Get-Field $decoded 'data'
    if ($null -eq $data -and $AllowNoData) { return [pscustomobject]@{} }
    if ($data -isnot [pscustomobject]) { Throw-ProbeError 'protocol' }
    return $data
}
function Convert-ProbeJson($Value) { return ConvertTo-Json -InputObject $Value -Depth 12 -Compress }
function Get-ProbeQuery([string]$Text,[string]$SearchMode,[string]$Extension) {
    $weights = switch ($SearchMode) {
        'name' { @(@{field='SYNOMDSearchFileName';weight=8.5;trailing_wildcard=$true}) }
        'content' { @(@{field='SYNOMDTextContent';weight=1}) }
        'all' { @(@{field='SYNOMDWildcard';weight=1},@{field='SYNOMDTextContent';weight=1},@{field='SYNOMDSearchFileName';weight=8.5;trailing_wildcard=$true}) }
    }
    $criteria = @()
    if ($Extension) { $criteria = @(@{field='SYNOMDExtension';value=$Extension.ToLowerInvariant()}) }
    $fields = @('SYNOMDPath','SYNOMDSharePath','SYNOMDFSName','SYNOMDIsDir','SYNOMDExtension','SYNOMDFSSize','SYNOMDContentModificationDate',
        'SYNOMDFSCreationDate','SYNOMDLastUsedDate','SYNOMDAuthors','SYNOMDOwnerUserName','SYNOMDCreator','SYNOMDTitle','SYNOMDAlbum','SYNOMDRecordingYear',
        'SYNOMDMusicalGenre','SYNOMDDurationSecond','SYNOMDAcquisitionMake','SYNOMDAcquisitionModel','SYNOMDISOSpeed','SYNOMDExposureTimeString','SYNOMDAperture',
        'SYNOMDResolutionWidthDPI','SYNOMDResolutionHeightDPI','SYNOMDOwnerUserID','SYNOMDOwnerGroupID','SYNOMDComposer','SYNOMDAudioSampleRate',
        'SYNOMDDescription','SYNOMDStarRating','SYNOMDAudioBitRate','SYNOMDVideoBitRate','SYNOMDCodecs')
    return @{keyword=(Convert-ProbeJson $Text);criteria_list=(Convert-ProbeJson @($criteria));search_weight_list=(Convert-ProbeJson @($weights));fields=(Convert-ProbeJson $fields);mode=$SearchMode}
}
function New-CountValues($Query,[string]$Sid) {
    return @{api='SYNO.Finder.FileIndexing.Indicate';version='1';method='indicate';_sid=$Sid;
        file_type=(Convert-ProbeJson @('file','document','audio','image','video'));
        keyword=$Query.keyword;criteria_list=$Query.criteria_list;search_weight_list=$Query.search_weight_list}
}
function New-SearchValues($Query,[string]$Sid,[string]$QueryId,[int]$Serial,[int]$Offset,[int]$Size) {
    $values = @{api='SYNO.Finder.FileIndexing.Search';version='1';method='search';_sid=$Sid;
        agent='"sus"';query_id=(Convert-ProbeJson $QueryId);query_serial=[string]$Serial;indice='[]';keyword=$Query.keyword;orig_keyword=$Query.keyword;
        criteria_list=$Query.criteria_list;from=[string]$Offset;size=[string]$Size;fields=$Query.fields;file_type='""';search_weight_list=$Query.search_weight_list;
        sorter_field='"relevance"';sorter_direction='"asc"';sorter_use_nature_sort='false';sorter_show_directory_first='false'}
    if ($Query.mode -ne 'name') { $values['highlight'] = '[{"field":"SYNOMDTextContent","num_fragments":10,"frag_length":200}]' }
    return $values
}
function Save-ProbeReport($Report,[string]$Path) {
    $temporary = $Path+'.tmp'
    [IO.File]::WriteAllText($temporary,(ConvertTo-Json -InputObject $Report -Depth 16),[Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $temporary -Destination $Path -Force
}
function Invoke-ProbeMode($SearchClient,$CountClient,[uri]$Endpoint,[string]$Sid,$Query,[string]$Scheduling,$Context,$Report,[string]$Path) {
    $row = [ordered]@{scheduling=$Scheduling;running=$true;first_page_ms=$null;indicate_ms=$null;search_active_ms=0;pagination_wall_ms=$null;total_ms=$null;
        search_requests=0;indicate_attempts=0;returned=0;files=0;folders=0;unique_returned=0;technical_totals=@();observed_end=$false;partial=$false;
        stop_reason=$null;native_counts=$null;native_count_matches=$null;errors=@();verified=$false}
    [void]$Report.runs.Add($row)
    Save-ProbeReport $Report $Path
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $identities = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $batches = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $queryId = [guid]::NewGuid().ToString('N')
    $offset=0; $emptyOffset=-1; $countOperation=$null; $searchOperation=$null
    try {
        while ($row.returned -lt $Context.MaxHits) {
            Assert-Continue $Context
            if ($row.search_requests -ge $Context.MaxPages) { $row.stop_reason='page_limit'; break }
            $size = [Math]::Min($(if ($offset -eq 0) {20} else {100}),$Context.MaxHits-$row.returned)
            $row.search_requests++
            $values = New-SearchValues $Query $Sid $queryId $row.search_requests $offset $size
            $searchOperation = Start-ProbeOperation $SearchClient $Endpoint $values
            $reply = Wait-ProbeOperation $searchOperation $Context
            $row.search_active_ms += $searchOperation.Clock.ElapsedMilliseconds
            $data = Get-ProbeData $reply
            $total = Get-Field $data 'total'
            $rawHits = Get-Field $data 'hits'
            if (($total -isnot [int] -and $total -isnot [long]) -or $total -lt 0 -or $rawHits -isnot [array]) { Throw-ProbeError 'protocol' }
            $hits = @($rawHits)
            if ($hits.Count -gt $size) { Throw-ProbeError 'protocol' }
            if ($row.first_page_ms -eq $null) {
                $row.first_page_ms = $timer.ElapsedMilliseconds
                $countOperation = Start-ProbeOperation $CountClient $Endpoint (New-CountValues $Query $Sid) 1
                if ($Scheduling -eq 'sequential') {
                    # Waiting here isolates Indicate from background pagination.
                    $null = Wait-ProbeOperation $countOperation $Context
                }
            }
            if ($row.technical_totals -notcontains $total) { $row.technical_totals += $total }
            $hasError = Get-Field $data 'has_error' $false
            $unavailable = Get-Field $data 'unavail' @()
            if ($hasError -isnot [bool] -or $unavailable -isnot [array]) { Throw-ProbeError 'protocol' }
            $row.partial = $row.partial -or $hasError -or $unavailable.Count -gt 0
            if (-not $hits.Count) {
                if ($row.partial) { $row.stop_reason='partial_response'; break }
                if ($emptyOffset -eq $offset) { $row.observed_end=$true; $row.stop_reason='observed_end'; break }
                $emptyOffset=$offset; continue
            }
            $emptyOffset=-1
            $batch = [Collections.Generic.List[string]]::new()
            foreach ($hit in $hits) {
                $share=Get-Field $hit 'SYNOMDSharePath'; $name=Get-Field $hit 'SYNOMDFSName'
                if ($share -isnot [string] -or -not $share -or $name -isnot [string] -or -not $name) { Throw-ProbeError 'protocol' }
                $identity = Convert-ProbeJson @($share,$name)
                $batch.Add($identity)
            }
            $signature=Convert-ProbeJson @($batch.ToArray())
            if (-not $batches.Add($signature)) { $row.stop_reason='repeated_page'; break }
            foreach ($identity in $batch) { [void]$identities.Add($identity) }
            $row.returned += $hits.Count
            foreach ($hit in $hits) {
                $isDir = Get-Field $hit 'SYNOMDIsDir' 'n'
                if ($isDir -is [bool]) { if ($isDir) { $row.folders++ } }
                elseif ($isDir -ceq 'y') { $row.folders++ }
                elseif ($isDir -cne 'n') { Throw-ProbeError 'protocol' }
            }
            $offset += $hits.Count
            Save-ProbeReport $Report $Path
            if ($row.partial) { $row.stop_reason='partial_response'; break }
        }
        if ($row.returned -ge $Context.MaxHits) { $row.stop_reason='cache_limit' }
    } catch {
        $safe=Get-ProbeError $_
        $row.errors += [ordered]@{operation='search';kind=$safe.kind;code=$safe.code}
        $row.stop_reason=$safe.kind
    } finally {
        $row.pagination_wall_ms=$timer.ElapsedMilliseconds
        if ($null -ne $countOperation) {
            try {
                $countReply=Wait-ProbeOperation $countOperation $Context
                $row.indicate_ms=$countOperation.Clock.ElapsedMilliseconds
                $row.indicate_attempts=$countReply.Attempts.Length
                foreach ($attempt in $countReply.Attempts) {
                    if ($attempt.Kind -ne 'ok') { $row.errors += [ordered]@{operation='indicate';kind=$attempt.Kind;http_status=$attempt.HttpStatus} }
                }
                $counts = Get-ProbeData $countReply
                $native=[ordered]@{}
                foreach ($category in @('file','document','audio','image','video')) {
                    $value = Get-Field $counts $category
                    if (($value -isnot [int] -and $value -isnot [long]) -or $value -lt 0) { Throw-ProbeError 'protocol' }
                    $native[$category]=$value
                }
                $row.native_counts=$native
                $row.native_count_matches=$native.file -eq $identities.Count
            } catch {
                $safe=Get-ProbeError $_
                $row.errors += [ordered]@{operation='indicate';kind=$safe.kind;code=$safe.code}
            }
            $countOperation.Cancel()
        }
        if ($null -ne $searchOperation) { $searchOperation.Cancel() }
        $row.total_ms=$timer.ElapsedMilliseconds
        $timer.Stop()
        $row.unique_returned=$identities.Count
        $row.files=$row.returned-$row.folders
        $row.verified=$row.observed_end -and -not $row.partial -and $row.returned -eq $identities.Count -and $row.native_count_matches -eq $true
        $row.running=$false
        Save-ProbeReport $Report $Path
    }
    return [pscustomobject]@{Row=$row;Identities=$identities}
}
function Invoke-SynologyComparison {
    $loginClient=$null; $searchClient=$null; $countClient=$null; $sid=$null; $credential=$null; $otpSecure=$null; $loginOperation=$null
    $oldProtocol=[Net.ServicePointManager]::SecurityProtocol
    $report=[ordered]@{tool='standalone-powershell';tool_version='1.0.0';contains_queries_paths_or_secrets=$false;passed=$false;
        order_caveat='NAS caches can favor the second run; use -First parallel for a reverse-order measurement.';
        search_timeout_seconds=$SearchTimeout;indicate_timeout_seconds=$CountTimeout;max_seconds=$MaxSeconds;max_pages=$MaxPages;max_hits=$MaxHits;
        runs=[Collections.Generic.List[object]]::new();comparison=$null;error=$null;logout_confirmed=$false}
    $context=@{Clock=[Diagnostics.Stopwatch]::StartNew();MaxSeconds=$MaxSeconds;MaxPages=$MaxPages;MaxHits=$MaxHits;CancelFile=$CancelFile}
    try {
        if ($CancelFile -and (Test-Path -LiteralPath $CancelFile)) { Throw-ProbeError 'cancelled' }
        if (-not $DsmUrl) { $DsmUrl=Read-Host 'DSM-Adresse (https://Server:Port)' }
        $endpoint=$null
        if (-not [uri]::TryCreate($DsmUrl,[UriKind]::Absolute,[ref]$endpoint) -or $endpoint.Scheme -ne 'https' -or $endpoint.UserInfo -or $endpoint.Query -or $endpoint.Fragment -or $DsmUrl -match '[\s\\]') { Throw-ProbeError 'invalid_https_address' }
        $endpoint=[uri]::new($endpoint.AbsoluteUri.TrimEnd('/')+'/webapi/entry.cgi')
        if (-not $Username) { $Username=Read-Host 'DSM-Benutzername' }
        $credential=Get-Credential -UserName $Username -Message 'DSM-Passwort fuer den lokalen Suchvergleich'
        if ($null -eq $credential) { Throw-ProbeError 'cancelled' }
        if (-not $WithoutOtp) { $otpSecure=Read-Host 'Aktueller 6-stelliger TOTP-Code (leer ohne 2FA)' -AsSecureString }
        $form=@{api='SYNO.API.Auth';version='6';method='login';account=$credential.UserName;passwd=$credential.GetNetworkCredential().Password;session='FileStation';format='sid'}
        try {
            if ($null -ne $otpSecure -and $otpSecure.Length -gt 0) {
                $otp=[Net.NetworkCredential]::new('', $otpSecure).Password
                if ($otp -cnotmatch '^[0-9]{6}$') { Throw-ProbeError 'invalid_otp_format' }
                $form['otp_code']=$otp
            }
            [Net.ServicePointManager]::SecurityProtocol=$oldProtocol -bor [Net.SecurityProtocolType]::Tls12
            $context.Clock.Restart()
            Assert-Continue $context
            $loginClient=New-ProbeClient 30
            $loginOperation=Start-ProbeOperation $loginClient $endpoint $form
        } finally { $form.Clear(); $otp=$null; $credential=$null; $otpSecure=$null }
        $auth=Get-ProbeData (Wait-ProbeOperation $loginOperation $context)
        $sid=Get-Field $auth 'sid'
        if ($sid -isnot [string] -or -not $sid) { Throw-ProbeError 'invalid_session_response' }
        $auth=$null
        $context.Clock.Restart() # Credential entry is not part of the test budget.
        $searchClient=New-ProbeClient $SearchTimeout
        $countClient=New-ProbeClient $CountTimeout
        $query=Get-ProbeQuery $Keyword $SearchMode $Extension
        $orders=if ($Mode -eq 'both') { if ($First -eq 'sequential') {@('sequential','parallel')} else {@('parallel','sequential')} } else {@($Mode)}
        $snapshots=[Collections.Generic.List[object]]::new()
        foreach ($scheduling in $orders) {
            Assert-Continue $context
            Write-Host ('Teste '+$scheduling+' ...')
            $result=Invoke-ProbeMode $searchClient $countClient $endpoint $sid $query $scheduling $context $report $ReportPath
            $snapshots.Add($result.Identities)
            Write-Host ('Fertig: '+$result.Row.returned+' geladen; '+$result.Row.total_ms+' ms')
            if (@($result.Row.errors | Where-Object {$_.kind -in @('session_expired','cancelled','time_limit')}).Count) { break }
        }
        if ($snapshots.Count -eq 2) { $report.comparison=[ordered]@{identical_returned_identities=$snapshots[0].SetEquals($snapshots[1])} }
        $report.passed=$report.runs.Count -eq @($orders).Count -and @($report.runs | Where-Object {-not $_.verified}).Count -eq 0
        if ($null -ne $report.comparison) { $report.passed=$report.passed -and $report.comparison.identical_returned_identities }
    } catch { $report.error=Get-ProbeError $_; $report.passed=$false }
    finally {
        if ($null -ne $loginOperation) { $loginOperation.Cancel() }
        if ($sid -and $null -ne $loginClient) {
            try {
                $logout=Start-ProbeOperation $loginClient $endpoint @{api='SYNO.API.Auth';version='6';method='logout';session='FileStation';_sid=$sid}
                $cleanup=@{Clock=[Diagnostics.Stopwatch]::StartNew();MaxSeconds=10;CancelFile=$null}
                $null=Get-ProbeData (Wait-ProbeOperation $logout $cleanup) -AllowNoData
                $report.logout_confirmed=$true
            } catch { $report['logout_error']=Get-ProbeError $_ }
        }
        foreach ($client in @($loginClient,$searchClient,$countClient)) { if ($null -ne $client) { $client.Dispose() } }
        [Net.ServicePointManager]::SecurityProtocol=$oldProtocol
        $sid=$null; $credential=$null; $otpSecure=$null; $query=$null; $snapshots=$null
        Save-ProbeReport $report $ReportPath
    }
    $report.runs | Select-Object scheduling,returned,folders,indicate_ms,pagination_wall_ms,total_ms,verified | Format-Table -AutoSize
    Write-Host ('Bericht: '+$ReportPath)
    if ($null -ne $report.error) { Write-Host ('Testfehler: '+$report.error.kind+'; Code: '+$report.error.code) }
    if ($report.Contains('logout_error')) { Write-Host 'Eigene Abmeldung nicht bestaetigt; siehe logout_error im Bericht.' }
    if (-not $report.passed) { Write-Host 'Vergleich nicht vollstaendig bestaetigt. Bereinigten JSON-Bericht pruefen.' }
}
if (-not $LibraryOnly) { Invoke-SynologyComparison }
