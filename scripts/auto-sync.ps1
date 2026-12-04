# Fundly auto-sync.
#  1. Saves a snapshot of your whole folder to the GitHub branch "autosave"
#     (never touches main, your current branch, or your staged files).
#  2. Pulls newer work from GitHub into main, only when it is safe
#     (you are on main, nothing unsaved, and it is a plain fast-forward).
#  3. Publishes finished commits: when main has commits that GitHub does not, it pushes them (a plain push,
#     never forced). Pushing main is what makes Render and Cloudflare deploy the app, so only commits made on
#     purpose go out; unfinished work stays on the "autosave" branch.
# If the computer is offline it quietly does nothing and tries again later.

$ErrorActionPreference = "Continue"
$env:GIT_TERMINAL_PROMPT = "0"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$logFile = Join-Path $env:LOCALAPPDATA "fundly-autosync.log"
function Log($message) { "$(Get-Date -Format s)  $message" | Add-Content -Path $logFile }
if ((Test-Path $logFile) -and ((Get-Item $logFile).Length -gt 200KB)) {
    Get-Content $logFile -Tail 200 | Set-Content $logFile
}

$mutex = New-Object System.Threading.Mutex($false, "Local\FundlyAutoSync")
if (-not $mutex.WaitOne(0)) { exit 0 }

try {
    # Offline? Do nothing, try again next time.
    git ls-remote --exit-code origin HEAD *> $null
    if ($LASTEXITCODE -ne 0) { Log "offline - skipped"; exit 0 }

    git fetch origin --quiet 2> $null
    if ($LASTEXITCODE -ne 0) { Log "fetch failed - skipped"; exit 0 }

    # ---- Pull: bring newer work from GitHub into main when it is safe ----
    $branch = (git rev-parse --abbrev-ref HEAD).Trim()
    $busy = (Test-Path ".git/MERGE_HEAD") -or (Test-Path ".git/rebase-merge") -or (Test-Path ".git/rebase-apply")
    $behind = [int](git rev-list --count HEAD..origin/main)
    if ($behind -gt 0) {
        $dirty = (git status --porcelain)
        if ($branch -ne "main") {
            Log "GitHub main has $behind new commit(s); not pulled because you are on branch '$branch'"
        } elseif ($busy -or $dirty) {
            Log "GitHub main has $behind new commit(s); not pulled because you have unsaved or unfinished work - ask Claude to merge"
        } else {
            git merge --ff-only origin/main --quiet 2> $null
            if ($LASTEXITCODE -eq 0) { Log "pulled $behind new commit(s) from GitHub main" }
            else { Log "pull needs attention (main and GitHub have diverged) - ask Claude" }
        }
    }

    # ---- Publish: send finished commits on main to GitHub (this starts the deploys) ----
    if ($branch -eq "main" -and -not $busy) {
        $ahead = [int](git rev-list --count origin/main..HEAD)
        if ($ahead -gt 0) {
            git merge-base --is-ancestor origin/main HEAD
            if ($LASTEXITCODE -eq 0) {
                git push origin main --quiet 2> $null
                if ($LASTEXITCODE -eq 0) { Log "published $ahead commit(s) to GitHub main (deploys start now)" }
                else { Log "publish failed - will retry on the next run" }
            } else {
                Log "not published: main and GitHub have diverged - ask Claude"
            }
        }
    }

    # ---- Save: snapshot the working folder to the "autosave" branch ----
    $tmpIndex = Join-Path $env:TEMP "fundly-autosync-index"
    Remove-Item $tmpIndex -Force -ErrorAction SilentlyContinue
    $env:GIT_INDEX_FILE = $tmpIndex
    try {
        git read-tree HEAD
        git add -A 2> $null
        $tree = (git write-tree).Trim()
    } finally {
        Remove-Item Env:GIT_INDEX_FILE -ErrorAction SilentlyContinue
        Remove-Item $tmpIndex -Force -ErrorAction SilentlyContinue
    }
    if (-not $tree) { Log "could not build snapshot"; exit 0 }

    # Parent: continue the existing autosave history, else start from HEAD.
    $local = (git rev-parse --verify --quiet refs/heads/autosave)
    $remote = (git rev-parse --verify --quiet refs/remotes/origin/autosave)
    if ($local -and $remote) {
        git merge-base --is-ancestor $local $remote
        $parent = if ($LASTEXITCODE -eq 0) { $remote } else { $local }
    } elseif ($remote) { $parent = $remote }
    elseif ($local) { $parent = $local }
    else { $parent = (git rev-parse HEAD).Trim() }

    $parentTree = (git rev-parse "$parent^{tree}").Trim()
    if ($tree -ne $parentTree) {
        $msg = "autosave $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
        $new = (git -c user.name="Nero" -c user.email="boundlesscloudstorage@gmail.com" commit-tree $tree -p $parent -m $msg).Trim()
        git update-ref refs/heads/autosave $new
        Log "snapshot saved ($msg)"
    }

    git push origin autosave --quiet 2> $null
    if ($LASTEXITCODE -eq 0) {
        $ahead = [int](git rev-list --count origin/autosave..autosave 2> $null)
        if ($tree -ne $parentTree) { Log "pushed autosave to GitHub" }
    } else {
        Log "push failed - will retry on the next run"
    }
} catch {
    Log "error: $($_.Exception.Message)"
} finally {
    $mutex.ReleaseMutex()
}
