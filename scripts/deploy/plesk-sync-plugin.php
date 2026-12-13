<?php
// Publishes the plugin ZIP built by the "Release" workflow (the releases v<version> of
// qgisred/QGISRed) into httpdocs/files/plugin/.
//
// Meant to run as a Plesk scheduled task ("Run a PHP script") every few minutes:
//   plesk-sync-plugin.php                                -> httpdocs/files/plugin
//   plesk-sync-plugin.php httpdocs/files/plugin-test     -> a test folder instead
//
// It can live in the account root or in a subfolder such as deploy/ (it finds the account root:
// the outermost folder that has httpdocs/), with the same .github-token as the other scripts.
//
// The script keeps a stamp (asset id + updated_at) for every asset it has published, and each run
// only compares those stamps with what GitHub reports: it does not look at the disk to decide
// whether something is new. An asset that is new, or that the workflow built and uploaded again
// (--clobber gives it a new id and date), is downloaded and replaces the ZIP on the server; one
// whose stamp is unchanged is skipped without downloading anything. The new ZIP is validated first
// and moved over the old one with an atomic rename, so a failure leaves the old one untouched.
// It never deletes anything: deleting a release on GitHub (for example an old beta) does not remove
// its ZIP from the server.
//
// The release asset is called QGISRed_v<version>.zip and is saved under the same name, which is
// where the download links of the website point to. Both betas (pre-releases) and official
// releases are published.

const REPO = 'qgisred/QGISRed';

// The account root is the outermost folder (this one or up to 3 levels above) that has httpdocs/ in
// it, so the script works both in the root and in a subfolder such as deploy/.
$root = null;
for ($d = __DIR__, $i = 0; $i < 4; $i++, $d = dirname($d)) {
    if (is_dir($d . '/httpdocs')) {
        $root = $d;
    }
}
if ($root === null) {
    fwrite(STDERR, 'ERROR: no httpdocs/ folder found in ' . __DIR__ . " or up to 3 levels above\n");
    exit(1);
}
$target = $argv[1] ?? 'httpdocs/files/plugin';
$stateDir = $root . '/.sync-state';

function logLine(string $msg): void
{
    global $stateDir;
    $line = '[' . date('Y-m-d H:i:s') . '] ' . $msg . "\n";
    echo $line;
    if (is_dir($stateDir)) {
        @file_put_contents($stateDir . '/sync-manual.log', $line, FILE_APPEND);
    }
}

function fail(string $msg): never
{
    logLine('ERROR: ' . $msg);
    exit(1);
}

function githubGet(string $url, string $token, string $accept, ?string $saveTo = null): array
{
    $ch = curl_init($url);
    $fh = $saveTo !== null ? fopen($saveTo, 'wb') : null;
    $opts = [
        CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . $token, 'Accept: ' . $accept, 'X-GitHub-Api-Version: 2022-11-28'],
        CURLOPT_USERAGENT => 'qgisred-plesk-sync',
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_CONNECTTIMEOUT => 15,
        CURLOPT_TIMEOUT => 300,
    ];
    if ($fh !== null) {
        $opts[CURLOPT_FILE] = $fh;
    } else {
        $opts[CURLOPT_RETURNTRANSFER] = true;
    }
    curl_setopt_array($ch, $opts);
    $body = curl_exec($ch);
    $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err = curl_error($ch);
    curl_close($ch);
    if ($fh !== null) {
        fclose($fh);
    }
    return ['code' => $code, 'body' => $body, 'error' => $err];
}



if (!preg_match('#^httpdocs/files/plugin[A-Za-z0-9._-]*$#', $target)) {
    fail("invalid target folder '$target'");
}
$tokenFile = is_file($root . '/.github-token') ? $root . '/.github-token' : __DIR__ . '/.github-token';
$token = is_file($tokenFile) ? trim((string) file_get_contents($tokenFile)) : '';
if ($token === '') {
    fail('missing token file ' . $tokenFile);
}
if (!is_dir($stateDir) && !mkdir($stateDir, 0700, true)) {
    fail('cannot create ' . $stateDir);
}
$lock = fopen($stateDir . '/lock-plugin', 'c');
if ($lock === false || !flock($lock, LOCK_EX | LOCK_NB)) {
    echo "another run is in progress, skipping\n";
    exit(0);
}
$targetDir = $root . '/' . $target;
if (!is_dir($targetDir) && !mkdir($targetDir, 0755, true)) {
    fail('cannot create ' . $targetDir);
}
$targetDir = realpath($targetDir);
$key = preg_replace('/[^A-Za-z0-9.-]+/', '_', $target);
$stampFile = "$stateDir/plugin-$key.stamps.json"; // "<tag>/<asset>" => "id updated_at"

$api = getenv('SYNC_GITHUB_API') ?: 'https://api.github.com'; // only overridden by tests
$res = githubGet($api . '/repos/' . REPO . '/releases?per_page=100', $token, 'application/vnd.github+json');
if ($res['code'] !== 200) {
    fail('GitHub answered HTTP ' . $res['code'] . ' ' . $res['error']);
}
$releases = json_decode((string) $res['body'], true);
if (!is_array($releases)) {
    fail('unexpected answer from GitHub');
}
$stamps = is_file($stampFile) ? (json_decode((string) file_get_contents($stampFile), true) ?: []) : [];

$status = 0;
foreach ($releases as $rel) {
    if (!preg_match('/^v(\d+\.\d+\.\d+)$/', (string) ($rel['tag_name'] ?? ''), $m) || !empty($rel['draft'])) {
        continue;
    }
    $version = $m[1];
    foreach (($rel['assets'] ?? []) as $asset) {
        if ($asset['name'] !== "QGISRed_v$version.zip") {
            continue; // not the plugin ZIP
        }
        $stampKey = $rel['tag_name'] . '/' . $asset['name'];
        $stamp = $asset['id'] . ' ' . ($asset['updated_at'] ?? '');
        $dest = "$targetDir/QGISRed_v$version.zip";
        if (($stamps[$stampKey] ?? null) === $stamp && is_file($dest)) {
            continue; // unchanged since it was published, and it is there
        }
        $existed = is_file($dest);
        $tmp = $dest . '.sync-tmp';
        logLine("downloading $version (" . round($asset['size'] / 1048576, 1) . ' MB)');
        $dl = githubGet($asset['url'], $token, 'application/octet-stream', $tmp);
        $problem = '';
        if ($dl['code'] !== 200 || !is_file($tmp) || filesize($tmp) !== $asset['size']) {
            $problem = "download failed (HTTP {$dl['code']} {$dl['error']})";
        } elseif (class_exists('ZipArchive')) {
            $zip = new ZipArchive();
            $ok = $zip->open($tmp, ZipArchive::CHECKCONS);
            if ($ok !== true || $zip->numFiles === 0) {
                $problem = 'the file is not a valid zip';
            } elseif ($zip->locateName('QGISRed/metadata.txt') === false) {
                $problem = 'the zip has no QGISRed/metadata.txt';
            }
            if ($ok === true) {
                $zip->close();
            }
        }
        if ($problem === '' && !rename($tmp, $dest)) {
            $problem = 'cannot move it into place';
        }
        if ($problem !== '') {
            @unlink($tmp);
            logLine("FAILED $version: $problem, " . ($existed ? 'the zip on the server was left as it was' : 'nothing was written') . ', will retry next run');
            $status = 1;
            continue;
        }
        $stamps[$stampKey] = $stamp;
        file_put_contents($stampFile . '.tmp', json_encode($stamps, JSON_UNESCAPED_SLASHES));
        rename($stampFile . '.tmp', $stampFile);
        logLine(($existed ? 'replaced ' : 'published ') . "$target/QGISRed_v$version.zip");
    }
}
exit($status);
