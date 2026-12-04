param(
    [Parameter(Mandatory=$true)][string[]]$Path,
    [Parameter(Mandatory=$true)][string]$Manifest
)
$ErrorActionPreference='Stop'
$files=New-Object System.Collections.Generic.List[string]
$seen=New-Object System.Collections.Generic.HashSet[string]
foreach($item in $Path){
    $resolved=Get-Item -LiteralPath $item
    $candidates=if($resolved.PSIsContainer){
        Get-ChildItem -LiteralPath $resolved.FullName -File | Where-Object {$_.Extension.ToLower() -in @('.doc','.docx')}
    }else{
        @($resolved)
    }
    foreach($file in $candidates){
        if($file.Extension.ToLower() -notin @('.doc','.docx')){throw ('Not a DOC/DOCX file: '+$file.FullName)}
        [void]$seen.Add($file.FullName)
    }
}
$files.AddRange([string[]]$seen)
if($files.Count -eq 0){throw 'No DOC/DOCX files found'}
$word=$null
$results=New-Object System.Collections.Generic.List[object]
try{
    $word=New-Object -ComObject Word.Application
    $word.Visible=$false
    $word.DisplayAlerts=0
    $word.ScreenUpdating=$false
    $word.AutomationSecurity=3
    $converter='Microsoft Word '+$word.Version
    foreach($file in $files){
        $pdf=[IO.Path]::ChangeExtension($file,'.pdf')
        if(Test-Path -LiteralPath $pdf){throw ('Refusing to overwrite existing PDF: '+$pdf)}
        $doc=$null
        try{
            $sourceHash=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLower()
            $doc=$word.Documents.Open($file,$false,$true,$false)
            $wordPages=$doc.ComputeStatistics(2)
            $doc.ExportAsFixedFormat($pdf,17)
            $doc.Close($false)
            $doc=$null
            if(-not (Test-Path -LiteralPath $pdf)){throw 'Word returned without creating the PDF'}
            $results.Add([pscustomobject]@{
                source=$file
                pdf=$pdf
                source_sha256=$sourceHash
                source_bytes=(Get-Item -LiteralPath $file).Length
                word_pages=$wordPages
                converter=$converter
                converted_at=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
                error=''
            })
            Write-Host ('CONVERTED '+[IO.Path]::GetFileName($file))
        }catch{
            if($doc -ne $null){try{$doc.Close($false)}catch{}}
            $results.Add([pscustomobject]@{source=$file;pdf=$pdf;error=$_.Exception.Message})
            Write-Warning ($file+': '+$_.Exception.Message)
        }
    }
}finally{
    if($word -ne $null){
        try{$word.Quit(0)}catch{}
        try{[void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)}catch{}
    }
    [GC]::Collect()
}
$manifestPath=[IO.Path]::GetFullPath($Manifest)
$parent=[IO.Path]::GetDirectoryName($manifestPath)
if(-not (Test-Path -LiteralPath $parent)){throw 'Manifest parent directory does not exist'}
[IO.File]::WriteAllText($manifestPath,($results | ConvertTo-Json -Depth 4),[Text.UTF8Encoding]::new($false))
Write-Host ('MANIFEST '+$manifestPath)
if(@($results | Where-Object {$_.error}).Count -gt 0){exit 2}
