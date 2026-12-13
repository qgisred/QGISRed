<?php
// Publishes the news built by the "Release news" workflow (the asset news.zip of the release "news" of
// qgisred/QGISRed) into httpdocs/files/news/, where the plugin reads them:
// files/news/<language>/news.json and the html file it points to.
//
// Meant to run as a Plesk scheduled task ("Run a PHP script") every few minutes:
//   plesk-sync-news.php                              -> httpdocs/files/news
//   plesk-sync-news.php httpdocs/files/news-test     -> a test folder instead
//
// It can live in the account root or in a subfolder such as deploy/ (it finds the account root: the
// outermost folder that has httpdocs/), with the same .github-token as the other scripts.
//
// The script keeps a stamp (asset id + updated_at) of what it published and each run only compares it
// with what GitHub reports. When the asset is new or changed, it downloads it and checks the whole ZIP
// before writing anything: only <language>/<file> entries with safe names, every language with a valid
// news.json whose html_url is a plain file name that is in the ZIP. If anything is wrong, nothing is
// written. Then it writes the html files first and every news.json last (each one through a temporary
// file and an atomic rename), so a client never reads a news.json whose html is not there yet.
// It never deletes anything: the older html files stay on the server.

const REPO = 'qgisred/QGISRed';
const TAG = 'news';
const ASSET = 'news.zip';
const MAX_FILE = 2097152;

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

$target = $argv[1] ?? 'httpdocs/files/news';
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




if (!preg_match('#^httpdocs/files/news[A-Za-z0-9._-]*$#', $target)) {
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
$lock = fopen($stateDir . '/lock-news', 'c');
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
$stampFile = "$stateDir/news-$key.stamp.json"; // {"stamp": "id updated_at", "files": [...]}

$api = getenv('SYNC_GITHUB_API') ?: 'https://api.github.com'; // only overridden by tests
$res = githubGet($api . '/repos/' . REPO . '/releases/tags/' . TAG, $token, 'application/vnd.github+json');
if ($res['code'] === 404) {
    logLine("no release '" . TAG . "' yet, nothing to do");
    exit(0);
}
if ($res['code'] !== 200) {
    fail('GitHub answered HTTP ' . $res['code'] . ' ' . $res['error']);
}
$asset = null;
foreach ((json_decode((string) $res['body'], true)['assets'] ?? []) as $a) {
    if ($a['name'] === ASSET) {
        $asset = $a;
    }
}
if ($asset === null) {
    logLine('asset ' . ASSET . ' is not in the release, nothing to do');
    exit(0);
}
$stamp = $asset['id'] . ' ' . ($asset['updated_at'] ?? '');
$state = is_file($stampFile) ? (json_decode((string) file_get_contents($stampFile), true) ?: []) : [];
if (($state['stamp'] ?? null) === $stamp) {
    $missing = false;
    foreach (($state['files'] ?? []) as $f) {
        if (!is_file("$targetDir/$f")) {
            $missing = true;
        }
    }
    if (!$missing) {
        exit(0); // unchanged since it was published, and the files are there
    }
}

logLine("new news ($stamp), downloading " . round($asset['size'] / 1024, 1) . ' KB');
$tmpZip = "$stateDir/" . ASSET;
$dl = githubGet($asset['url'], $token, 'application/octet-stream', $tmpZip);
if ($dl['code'] !== 200 || !is_file($tmpZip) || filesize($tmpZip) !== $asset['size']) {
    @unlink($tmpZip);
    fail("download failed (HTTP {$dl['code']} {$dl['error']}), will retry next run");
}
if (!class_exists('ZipArchive')) {
    @unlink($tmpZip);
    fail('the PHP zip extension is not available');
}

$written = [];
try {
    $zip = new ZipArchive();
    if ($zip->open($tmpZip, ZipArchive::CHECKCONS) !== true) {
        throw new RuntimeException('the file is not a valid zip');
    }
    // 1. check every entry and read it into memory (they are small), before writing anything
    $files = []; // "lang/name" => content
    for ($i = 0; $i < $zip->numFiles; $i++) {
        $name = $zip->getNameIndex($i);
        if (substr($name, -1) === '/') {
            continue; // folder entry
        }
        if (!preg_match('#^([a-z]{2})/([A-Za-z0-9._-]+)$#', $name)) {
            throw new RuntimeException("unexpected entry '$name'");
        }
        $stat = $zip->statIndex($i);
        if ($stat['size'] > MAX_FILE) {
            throw new RuntimeException("entry '$name' is too large");
        }
        $files[$name] = (string) $zip->getFromIndex($i);
    }
    $zip->close();
    $langs = [];
    foreach (array_keys($files) as $name) {
        $langs[explode('/', $name)[0]] = true;
    }
    if (!$langs) {
        throw new RuntimeException('the zip has no files');
    }
    $jsons = [];
    foreach (array_keys($langs) as $lang) {
        $json = json_decode($files["$lang/news.json"] ?? '', true);
        if (!is_array($json)) {
            throw new RuntimeException("$lang/news.json is missing or not valid JSON");
        }
        foreach (['id', 'title', 'html_url'] as $k) {
            if (!isset($json[$k]) || !is_string($json[$k]) || trim($json[$k]) === '') {
                throw new RuntimeException("$lang/news.json: '$k' is missing or empty");
            }
        }
        if (!preg_match('/^[A-Za-z0-9._-]+\.html?$/', $json['html_url']) || !isset($files["$lang/" . $json['html_url']]) || $files["$lang/" . $json['html_url']] === '') {
            throw new RuntimeException("$lang/news.json points to '{$json['html_url']}', which is not in the zip");
        }
        $jsons[$lang] = $json['id'];
    }

    // 2. write: every file but the news.json first, the news.json files last
    $order = array_keys($files);
    usort($order, fn($x, $y) => [substr($x, -10) === '/news.json' ? 1 : 0, $x] <=> [substr($y, -10) === '/news.json' ? 1 : 0, $y]);
    foreach ($order as $name) {
        $dst = "$targetDir/$name";
        if (!is_dir(dirname($dst)) && !mkdir(dirname($dst), 0755, true)) {
            throw new RuntimeException('cannot create ' . dirname($name));
        }
        if (is_file($dst) && file_get_contents($dst) === $files[$name]) {
            $written[] = $name;
            continue; // already the same
        }
        $tmp = $dst . '.sync-tmp';
        if (file_put_contents($tmp, $files[$name]) === false || !rename($tmp, $dst)) {
            @unlink($tmp);
            throw new RuntimeException("cannot write $name");
        }
        $written[] = $name;
    }
    file_put_contents($stampFile . '.tmp', json_encode(['stamp' => $stamp, 'files' => array_keys($files)]));
    rename($stampFile . '.tmp', $stampFile);
    $summary = [];
    foreach ($jsons as $lang => $id) {
        $summary[] = "$lang=$id";
    }
    logLine("published news at $target/: " . count($files) . ' files (' . implode(', ', $summary) . ')');
    $status = 0;
} catch (Throwable $e) {
    logLine('FAILED, will retry next run: ' . $e->getMessage() . ($written ? ' (' . count($written) . ' files had already been written)' : ' (nothing was written)'));
    $status = 1;
} finally {
    @unlink($tmpZip);
}
exit($status);
