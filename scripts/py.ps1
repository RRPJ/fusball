# No param() or [CmdletBinding()] block: PowerShell must forward all flags
# (such as -v, -m, -c, --version) verbatim via $args without parameter binding.

$checkoutRoot = (Resolve-Path -LiteralPath (Join-Path -Path $PSScriptRoot -ChildPath '..')).ProviderPath
$venvRelPath = Join-Path -Path '.venv' -ChildPath 'Scripts\python.exe'
$localPython = Join-Path -Path $checkoutRoot -ChildPath $venvRelPath

$resolvedPython = $null
$checkedPaths = [System.Collections.Generic.List[string]]::new()
$gitNote = $null

$checkedPaths.Add($localPython)
if (Test-Path -LiteralPath $localPython -PathType Leaf) {
    $resolvedPython = $localPython
} else {
    $gitCmd = Get-Command -Name 'git' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $gitCmd) {
        $gitNote = 'git was not found on PATH, so primary checkout lookup was skipped.'
    } else {
        $previousEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $PSNativeCommandUseErrorActionPreference = $false
        try {
            $gitOutput = & $gitCmd.Source -C $checkoutRoot rev-parse --git-common-dir 2>$null
            $gitExitCode = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $previousEap
        }

        $commonDirRaw = $gitOutput | Select-Object -First 1
        if ($gitExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace($commonDirRaw)) {
            $commonDirTrimmed = $commonDirRaw.Trim()
            if ([System.IO.Path]::IsPathRooted($commonDirTrimmed)) {
                $commonDirCandidate = $commonDirTrimmed
            } else {
                $commonDirCandidate = Join-Path -Path $checkoutRoot -ChildPath $commonDirTrimmed
            }

            if (Test-Path -LiteralPath $commonDirCandidate) {
                $commonDirResolved = (Resolve-Path -LiteralPath $commonDirCandidate).ProviderPath
            } else {
                $commonDirResolved = [System.IO.Path]::GetFullPath($commonDirCandidate)
            }

            $primaryRoot = Split-Path -Path $commonDirResolved -Parent
            if (-not [string]::IsNullOrWhiteSpace($primaryRoot)) {
                $primaryPython = Join-Path -Path $primaryRoot -ChildPath $venvRelPath
                if (-not $primaryPython.Equals($localPython, [System.StringComparison]::OrdinalIgnoreCase)) {
                    $checkedPaths.Add($primaryPython)
                    if (Test-Path -LiteralPath $primaryPython -PathType Leaf) {
                        $resolvedPython = $primaryPython
                    }
                }
            }
        } else {
            $gitNote = "git rev-parse --git-common-dir failed for '$checkoutRoot'."
        }
    }
}

if ($null -eq $resolvedPython) {
    [Console]::Error.WriteLine('ERROR: Could not find a repository virtual environment (.venv\Scripts\python.exe).')
    [Console]::Error.WriteLine('Checked:')
    foreach ($checkedPath in $checkedPaths) {
        [Console]::Error.WriteLine("  - $checkedPath")
    }
    if ($null -ne $gitNote) {
        [Console]::Error.WriteLine("Note: $gitNote")
    }
    [Console]::Error.WriteLine('')
    [Console]::Error.WriteLine('Create and populate .venv in the primary checkout (or this worktree):')
    [Console]::Error.WriteLine('  python -m venv .venv')
    [Console]::Error.WriteLine('  .\.venv\Scripts\python.exe -m pip install --upgrade pip')
    [Console]::Error.WriteLine('  .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt')
    exit 1
}

$forwardArgs = @($args)
$hasNativeArgPassing = $null -ne (Get-Variable -Name 'PSNativeCommandArgumentPassing' -ErrorAction SilentlyContinue)
if ($hasNativeArgPassing) {
    $PSNativeCommandArgumentPassing = 'Windows'
} elseif ($forwardArgs.Count -gt 0) {
    # Windows PowerShell 5.1 (and PS < 7.3) drops empty strings and leaves embedded
    # quotes unescaped for native exes. Wrapping whitespace/quote args in outer quotes
    # with CRT "" escaping keeps PowerShell's NeedQuotes false so it emits them verbatim.
    $escapedArgs = [System.Collections.Generic.List[string]]::new($forwardArgs.Count)
    foreach ($rawArg in $forwardArgs) {
        $text = if ($null -eq $rawArg) { '' } else { [string]$rawArg }
        if ($text.Length -eq 0) {
            $escapedArgs.Add('""')
        } elseif ($text -match '[\s"]') {
            $escaped = [regex]::Replace($text, '(\\*)"', '$1$1""')
            $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
            $escapedArgs.Add('"' + $escaped + '"')
        } else {
            $escapedArgs.Add($text)
        }
    }
    $forwardArgs = $escapedArgs.ToArray()
}

$previousEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false
try {
    if ($MyInvocation.ExpectingInput) {
        $input | & $resolvedPython @forwardArgs
    } else {
        & $resolvedPython @forwardArgs
    }
    $exitCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $previousEap
}
exit $exitCode
