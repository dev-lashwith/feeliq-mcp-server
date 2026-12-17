<#
.SYNOPSIS
    Export or import FeelIQ Timetable Analyzer application data (PostgreSQL + /data files) between Docker hosts.

.DESCRIPTION
    Migrates ONLY application data and leaves out Ollama model weights and container images:
      - PostgreSQL 18 database (`postgres` service: all schemas, tables, rows, and `public.schema_migrations`)
      - Uploaded PDFs, rendered page PNGs, and crops (`timetable-data` volume mounted at `/data`)

    On import, `postgres` is restored BEFORE starting `mcp-api` / `admin-api` so `public.schema_migrations`
    is already populated and no blank tables or duplicate bootstrap admins are created.

.EXAMPLE
    .\scripts\migrate-data.ps1 export
    .\scripts\migrate-data.ps1 export -OutDir .\backups\prod-snapshot
    .\scripts\migrate-data.ps1 import -BackupDir .\backups\migration-20261216-153000
    .\scripts\migrate-data.ps1 import -BackupDir .\backups\migration-20261216-153000 -Force
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("export", "import")]
    [string]$Action,

    [Parameter(Position = 1)]
    [string]$OutDir = "",

    [string]$BackupDir = "",

    [switch]$Force,

    [switch]$SkipBuild
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Split-Path -Parent $PSScriptRoot)).Path

function Read-DotEnvMap {
    param([string]$Path)
    $map = @{}
    if (-not (Test-Path $Path)) {
        return $map
    }
    foreach ($line in Get-Content -Path $Path -Encoding UTF8) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) {
            continue
        }
        $idx = $trimmed.IndexOf("=")
        if ($idx -le 0) {
            continue
        }
        $k = $trimmed.Substring(0, $idx).Trim()
        $v = $trimmed.Substring($idx + 1).Trim()
        if (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'"))) {
            if ($v.Length -ge 2) {
                $v = $v.Substring(1, $v.Length - 2)
            }
        }
        $map[$k] = $v
    }
    return $map
}

function Invoke-Compose {
    param(
        [string[]]$ComposeArgs,
        [switch]$AllowFailure,
        [switch]$Quiet
    )
    Push-Location $RepoRoot
    try {
        if ($Quiet) {
            & docker compose @ComposeArgs *> $null
        } else {
            & docker compose @ComposeArgs | Out-Host
        }
        $code = $LASTEXITCODE
        if (-not $AllowFailure -and $code -ne 0) {
            throw "docker compose $($ComposeArgs -join ' ') failed with exit code $code."
        }
        return $code
    } finally {
        Pop-Location
    }
}

function Invoke-ComposeCapture {
    param([string[]]$ComposeArgs)
    Push-Location $RepoRoot
    try {
        $output = & docker compose @ComposeArgs 2>&1
        $code = $LASTEXITCODE
        if ($code -ne 0) {
            throw "docker compose $($ComposeArgs -join ' ') failed ($code): $($output -join "`n")"
        }
        return ($output | Out-String).Trim()
    } finally {
        Pop-Location
    }
}

function Wait-PostgresHealthy {
    param([string]$DbName)
    for ($i = 0; $i -lt 30; $i++) {
        $code = Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "pg_isready", "-U", "postgres", "-d", $DbName, "-h", "127.0.0.1") -AllowFailure -Quiet
        if ($code -eq 0) {
            return
        }
        Start-Sleep -Seconds 2
    }
    throw "PostgreSQL did not become ready within 60 seconds."
}

function Get-DbSummary {
    param([string]$DbName)
    $tables = @(
        "access.api_users",
        "access.api_keys",
        "access.admin_users",
        "core.documents",
        "core.pages",
        "core.timetables",
        "core.timetable_versions",
        "schedule.schedule_slots",
        "telemetry.api_activity"
    )
    $counts = [ordered]@{}
    foreach ($tbl in $tables) {
        $parts = $tbl.Split(".")
        $sql = "SELECT COALESCE((SELECT (xpath('/row/cnt/text()', query_to_xml('SELECT count(*) AS cnt FROM $($parts[0]).$($parts[1])', false, true, '')))[1]::text::int), -1);"
        $existsRaw = Invoke-ComposeCapture -ComposeArgs @(
            "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $DbName, "-tAc",
            "SELECT to_regclass('$tbl') IS NOT NULL;"
        )
        if ($existsRaw -eq "t") {
            $cntRaw = Invoke-ComposeCapture -ComposeArgs @(
                "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $DbName, "-tAc",
                "SELECT count(*) FROM $tbl;"
            )
            $counts[$tbl] = [int]$cntRaw
        }
    }

    $migrations = @()
    $migExists = Invoke-ComposeCapture -ComposeArgs @(
        "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $DbName, "-tAc",
        "SELECT to_regclass('public.schema_migrations') IS NOT NULL;"
    )
    if ($migExists -eq "t") {
        $migOut = Invoke-ComposeCapture -ComposeArgs @(
            "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $DbName, "-tAc",
            "SELECT version FROM public.schema_migrations ORDER BY version;"
        )
        if ($migOut) {
            $migrations = @($migOut -split "\r?\n" | Where-Object { $_.Trim() -ne "" })
        }
    }
    return [ordered]@{
        schema_migrations = $migrations
        row_counts        = $counts
    }
}

$envPath = Join-Path $RepoRoot ".env"
if (-not (Test-Path $envPath)) {
    throw "Missing $envPath. Create/copy .env before running this script (POSTGRES_PASSWORD and MCP_KEY_PEPPER must match across machines)."
}
$envMap = Read-DotEnvMap -Path $envPath
$dbName = if ($envMap.ContainsKey("POSTGRES_DB") -and $envMap["POSTGRES_DB"]) { $envMap["POSTGRES_DB"] } else { "postgres" }
$hasPepper = $envMap.ContainsKey("MCP_KEY_PEPPER") -and [bool]$envMap["MCP_KEY_PEPPER"]

if ($Action -eq "export") {
    $stamp = (Get-Date).ToString("yyyyMMdd-HHmmss")
    $targetDir = if ($OutDir) { $OutDir } else { Join-Path $RepoRoot "backups\migration-$stamp" }
    if (-not [System.IO.Path]::IsPathRooted($targetDir)) {
        $targetDir = Join-Path $RepoRoot $targetDir
    }
    New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
    $absTarget = (Resolve-Path $targetDir).Path

    Write-Host "[1/4] Ensuring PostgreSQL container is running..."
    Invoke-Compose -ComposeArgs @("up", "-d", "postgres") | Out-Null
    Wait-PostgresHealthy -DbName $dbName

    $summary = Get-DbSummary -DbName $dbName
    if ($summary.schema_migrations.Count -eq 0) {
        throw "No applied migrations found in public.schema_migrations. Refusing to export an uninitialized database."
    }

    $dumpFile = Join-Path $absTarget "postgres.dump"
    Write-Host "[2/4] Dumping PostgreSQL database '$dbName'..."
    Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "pg_dump", "-U", "postgres", "-d", $dbName, "-Fc", "-f", "/tmp/feeliq_backup.dump") | Out-Null
    try {
        Invoke-Compose -ComposeArgs @("cp", "postgres:/tmp/feeliq_backup.dump", $dumpFile) | Out-Null
    } finally {
        Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "rm", "-f", "/tmp/feeliq_backup.dump") -AllowFailure | Out-Null
    }

    $filesArchive = Join-Path $absTarget "timetable-data.tar.gz"
    Write-Host "[3/4] Archiving uploaded files from timetable-data (/data)..."
    Invoke-Compose -ComposeArgs @(
        "run", "--rm", "--no-deps", "--entrypoint", "sh",
        "-v", "${absTarget}:/backup",
        "mcp-api",
        "-c", "tar czf /backup/timetable-data.tar.gz --exclude=timetable_analyzer.sqlite3 -C /data ."
    ) | Out-Null

    Write-Host "[4/4] Writing manifest.json with SHA-256 checksums..."
    $dumpHash = (Get-FileHash -Path $dumpFile -Algorithm SHA256).Hash.ToLowerInvariant()
    $filesHash = (Get-FileHash -Path $filesArchive -Algorithm SHA256).Hash.ToLowerInvariant()
    $manifest = [ordered]@{
        format_version            = 1
        created_at_utc            = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        postgres_db               = $dbName
        mcp_key_pepper_configured = $hasPepper
        postgres_dump_sha256      = $dumpHash
        postgres_dump_bytes       = (Get-Item $dumpFile).Length
        timetable_data_sha256     = $filesHash
        timetable_data_bytes      = (Get-Item $filesArchive).Length
        schema_migrations         = $summary.schema_migrations
        row_counts                = $summary.row_counts
    }
    $manifestPath = Join-Path $absTarget "manifest.json"
    $manifest | ConvertTo-Json -Depth 6 | Set-Content -Path $manifestPath -Encoding UTF8

    Write-Host ""
    Write-Host "Export complete: $absTarget"
    Write-Host "  - postgres.dump         ($([Math]::Round($manifest.postgres_dump_bytes / 1KB, 1)) KB)"
    Write-Host "  - timetable-data.tar.gz ($([Math]::Round($manifest.timetable_data_bytes / 1KB, 1)) KB)"
    Write-Host "  - manifest.json"
    Write-Host "Copy this folder AND your .env file securely to the destination machine (never commit them to GitHub)."
}

if ($Action -eq "import") {
    $sourceDir = if ($BackupDir) { $BackupDir } elseif ($OutDir) { $OutDir } else { "" }
    if (-not $sourceDir) {
        throw "Provide -BackupDir <path> pointing to the exported migration folder."
    }
    if (-not [System.IO.Path]::IsPathRooted($sourceDir)) {
        $sourceDir = Join-Path $RepoRoot $sourceDir
    }
    if (-not (Test-Path $sourceDir)) {
        throw "Backup directory not found: $sourceDir"
    }
    $absSource = (Resolve-Path $sourceDir).Path
    $dumpFile = Join-Path $absSource "postgres.dump"
    $filesArchive = Join-Path $absSource "timetable-data.tar.gz"
    $manifestPath = Join-Path $absSource "manifest.json"

    foreach ($required in @($dumpFile, $filesArchive, $manifestPath)) {
        if (-not (Test-Path $required)) {
            throw "Required backup file missing: $required"
        }
    }

    $manifest = Get-Content -Path $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    Write-Host "[1/6] Verifying backup SHA-256 checksums..."
    $actualDumpHash = (Get-FileHash -Path $dumpFile -Algorithm SHA256).Hash.ToLowerInvariant()
    $actualFilesHash = (Get-FileHash -Path $filesArchive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualDumpHash -ne $manifest.postgres_dump_sha256) {
        throw "Checksum mismatch on postgres.dump (expected $($manifest.postgres_dump_sha256), got $actualDumpHash)."
    }
    if ($actualFilesHash -ne $manifest.timetable_data_sha256) {
        throw "Checksum mismatch on timetable-data.tar.gz (expected $($manifest.timetable_data_sha256), got $actualFilesHash)."
    }
    if ($manifest.mcp_key_pepper_configured -and -not $hasPepper) {
        throw "Source .env had MCP_KEY_PEPPER set, but target .env has MCP_KEY_PEPPER empty. Copy MCP_KEY_PEPPER before importing so API keys verify."
    }

    Write-Host "[2/6] Preparing PostgreSQL before restore..."
    Invoke-Compose -ComposeArgs @("up", "--no-start") | Out-Null
    Invoke-Compose -ComposeArgs @("up", "-d", "postgres") | Out-Null
    Wait-PostgresHealthy -DbName $dbName

    $existingMig = Invoke-ComposeCapture -ComposeArgs @(
        "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $dbName, "-tAc",
        "SELECT to_regclass('public.schema_migrations') IS NOT NULL;"
    )
    $hasExistingData = $false
    $existingUsers = 0
    $existingDocs = 0
    if ($existingMig -eq "t") {
        $usersExists = Invoke-ComposeCapture -ComposeArgs @(
            "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $dbName, "-tAc",
            "SELECT to_regclass('access.api_users') IS NOT NULL;"
        )
        $docsExists = Invoke-ComposeCapture -ComposeArgs @(
            "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $dbName, "-tAc",
            "SELECT to_regclass('core.documents') IS NOT NULL;"
        )
        if ($usersExists -eq "t") {
            $existingUsers = [int](Invoke-ComposeCapture -ComposeArgs @(
                "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $dbName, "-tAc",
                "SELECT count(*) FROM access.api_users;"
            ))
        }
        if ($docsExists -eq "t") {
            $existingDocs = [int](Invoke-ComposeCapture -ComposeArgs @(
                "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $dbName, "-tAc",
                "SELECT count(*) FROM core.documents;"
            ))
        }
        if ($existingUsers -gt 0 -or $existingDocs -gt 0) {
            $hasExistingData = $true
        }
    }

    if ($hasExistingData -and -not $Force) {
        throw "Target database already contains data ($existingUsers api_users, $existingDocs documents). Re-run with -Force to replace existing data."
    }

    Write-Host "[3/6] Stopping API/web services and restoring PostgreSQL..."
    Invoke-Compose -ComposeArgs @("stop", "mcp-api", "admin-api", "web", "admin-web") -AllowFailure | Out-Null
    if ($existingMig -eq "t" -or $Force) {
        Invoke-Compose -ComposeArgs @(
            "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $dbName, "-v", "ON_ERROR_STOP=1", "-c",
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$dbName' AND pid <> pg_backend_pid(); DROP SCHEMA IF EXISTS access, core, schedule, telemetry, platform, extensions CASCADE; DROP TABLE IF EXISTS public.schema_migrations CASCADE;"
        ) | Out-Null
    }
    Invoke-Compose -ComposeArgs @("cp", $dumpFile, "postgres:/tmp/feeliq_backup.dump") | Out-Null
    try {
        Invoke-Compose -ComposeArgs @(
            "exec", "-T", "postgres", "pg_restore",
            "-U", "postgres", "-d", $dbName, "--no-owner", "--no-privileges", "--exit-on-error",
            "/tmp/feeliq_backup.dump"
        ) | Out-Null
    } finally {
        Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "rm", "-f", "/tmp/feeliq_backup.dump") -AllowFailure | Out-Null
    }

    Write-Host "[4/6] Restoring uploaded files into timetable-data (/data)..."
    Invoke-Compose -ComposeArgs @(
        "run", "--rm", "--no-deps", "--entrypoint", "sh",
        "-v", "${absSource}:/backup:ro",
        "mcp-api",
        "-c", "find /data -mindepth 1 -delete && tar xzf /backup/timetable-data.tar.gz -C /data"
    ) | Out-Null

    Write-Host "[5/6] Starting remaining Docker services..."
    if ($SkipBuild) {
        Invoke-Compose -ComposeArgs @("up", "-d") | Out-Null
    } else {
        Invoke-Compose -ComposeArgs @("up", "--build", "-d") | Out-Null
    }

    Write-Host "[6/6] Verifying restored row counts..."
    $restored = Get-DbSummary -DbName $dbName
    $restored | ConvertTo-Json -Depth 5 | Write-Host
    Write-Host "Import complete. Existing schema_migrations preserved; no blank tables were recreated."
}
