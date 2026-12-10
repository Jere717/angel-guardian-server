<?php
ini_set('display_errors', '0');
error_reporting(E_ALL);

$angelGuardianV2PrivateConfig = [];
$documentRoot = realpath($_SERVER['DOCUMENT_ROOT'] ?? '');
if ($documentRoot !== false) {
    $privateConfigCandidate = dirname($documentRoot)
        . DIRECTORY_SEPARATOR . 'private'
        . DIRECTORY_SEPARATOR . 'angel-guardian-v2.php';

    if (file_exists($privateConfigCandidate)) {
        $privateConfigPath = realpath($privateConfigCandidate);
        $documentRootPrefix = rtrim($documentRoot, DIRECTORY_SEPARATOR) . DIRECTORY_SEPARATOR;
        if (
            $privateConfigPath === false
            || !is_file($privateConfigPath)
            || !is_readable($privateConfigPath)
            || $privateConfigPath === $documentRoot
            || strpos($privateConfigPath, $documentRootPrefix) === 0
        ) {
            error_log('Angel Guardian: private config must be readable and outside the document root.');
            http_response_code(500);
            header('Content-Type: application/json; charset=utf-8');
            echo json_encode(['error' => 'Private server configuration is invalid.']);
            exit;
        }

        $loadedPrivateConfig = require $privateConfigPath;
        if (!is_array($loadedPrivateConfig)) {
            error_log('Angel Guardian: private config must return an array.');
            http_response_code(500);
            header('Content-Type: application/json; charset=utf-8');
            echo json_encode(['error' => 'Private server configuration is invalid.']);
            exit;
        }

        foreach ($loadedPrivateConfig as $key => $value) {
            if (!is_string($key) || !is_string($value)) {
                error_log('Angel Guardian: private config values must be strings.');
                http_response_code(500);
                header('Content-Type: application/json; charset=utf-8');
                echo json_encode(['error' => 'Private server configuration is invalid.']);
                exit;
            }
        }

        $angelGuardianV2PrivateConfig = $loadedPrivateConfig;
    }
}

$localConfigCandidate = __DIR__ . DIRECTORY_SEPARATOR . 'config.local.php';
if (file_exists($localConfigCandidate) && is_readable($localConfigCandidate)) {
    $loadedLocalConfig = require $localConfigCandidate;
    if (is_array($loadedLocalConfig)) {
        $angelGuardianV2PrivateConfig = array_merge($angelGuardianV2PrivateConfig, $loadedLocalConfig);
    }
}

function required_env(string $name): string
{
    $value = optional_env($name);
    if (trim($value) === '') {
        error_log("Angel Guardian: required environment variable {$name} is missing.");
        http_response_code(500);
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode(['error' => 'Server configuration is incomplete.']);
        exit;
    }

    return trim($value);
}

function optional_env(string $name, string $fallback = ''): string
{
    $value = getenv($name);
    if ($value !== false) {
        return trim($value);
    }

    global $angelGuardianV2PrivateConfig;
    $value = $angelGuardianV2PrivateConfig[$name] ?? $fallback;
    return is_string($value) ? trim($value) : $fallback;
}

define('DB_HOST', optional_env('ANGEL_GUARDIAN_V2_DB_HOST', 'localhost'));
define('DB_USER', required_env('ANGEL_GUARDIAN_V2_DB_USER'));
define('DB_PASS', required_env('ANGEL_GUARDIAN_V2_DB_PASSWORD'));
define('DB_NAME', required_env('ANGEL_GUARDIAN_V2_DB_NAME'));
define('DB_DRIVER', optional_env('ANGEL_GUARDIAN_V2_DB_DRIVER', 'mysql'));
define('API_VERSION', '2.0');
define('API_KEY', optional_env('ANGEL_GUARDIAN_V2_API_KEY'));
define('WEB_ADMIN_TOKEN', optional_env('ANGEL_GUARDIAN_V2_WEB_ADMIN_TOKEN'));
define('CRON_TOKEN', optional_env('ANGEL_GUARDIAN_V2_CRON_TOKEN'));
define(
    'FIREBASE_SERVICE_ACCOUNT_PATH',
    optional_env('ANGEL_GUARDIAN_V2_FIREBASE_SERVICE_ACCOUNT_PATH')
);
define('LOG_FILE', optional_env('ANGEL_GUARDIAN_V2_API_LOG_FILE', __DIR__ . '/api.log'));
define('DEBUG_MODE', false);

if (API_KEY === '' && WEB_ADMIN_TOKEN === '') {
    error_log('Angel Guardian: configure ANGEL_GUARDIAN_V2_API_KEY or ANGEL_GUARDIAN_V2_WEB_ADMIN_TOKEN.');
    http_response_code(500);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['error' => 'Server authentication is not configured.']);
    exit;
}

function get_db()
{
    static $pdo = null;
    if ($pdo !== null) {
        return $pdo;
    }

    $dsn = DB_DRIVER === 'pgsql'
        ? 'pgsql:host=' . DB_HOST . ';dbname=' . DB_NAME
        : 'mysql:host=' . DB_HOST . ';dbname=' . DB_NAME . ';charset=utf8mb4';
    $pdo = new PDO($dsn, DB_USER, DB_PASS, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        PDO::ATTR_EMULATE_PREPARES => false,
    ]);

    return $pdo;
}

function log_api($message, $level = 'INFO')
{
    if (!DEBUG_MODE && $level === 'INFO') {
        return;
    }

    error_log('[' . date('Y-m-d H:i:s') . "] [{$level}] {$message}\n", 3, LOG_FILE);
}

function json_response($data, $status_code = 200)
{
    http_response_code($status_code);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
}

function get_api_key_from_request()
{
    $key = $_SERVER['HTTP_X_API_KEY'] ?? $_SERVER['REDIRECT_HTTP_X_API_KEY'] ?? null;
    return is_string($key) && $key !== '' ? $key : null;
}

function get_bearer_token_from_request()
{
    $authorization = $_SERVER['HTTP_AUTHORIZATION'] ?? $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] ?? null;
    if (!is_string($authorization) || !preg_match('/^\s*Bearer\s+(\S+)\s*$/i', $authorization, $matches)) {
        return null;
    }

    return $matches[1];
}

function is_configured_token($provided_token, array $configured_tokens)
{
    if (!is_string($provided_token) || $provided_token === '') {
        return false;
    }

    foreach ($configured_tokens as $configured_token) {
        if (
            is_string($configured_token)
            && $configured_token !== ''
            && hash_equals($configured_token, $provided_token)
        ) {
            return true;
        }
    }

    return false;
}

function verify_api_key_silent()
{
    $provided_token = get_api_key_from_request() ?? get_bearer_token_from_request();
    return is_configured_token($provided_token, [API_KEY, WEB_ADMIN_TOKEN]);
}

function verify_cron_key_silent()
{
    $provided_cron_token = $_SERVER['HTTP_X_CRON_TOKEN'] ?? null;
    if (is_configured_token($provided_cron_token, [CRON_TOKEN])) {
        return true;
    }

    return is_configured_token(get_api_key_from_request(), [API_KEY]);
}

function verify_web_admin_token_silent()
{
    $provided_token = get_api_key_from_request() ?? get_bearer_token_from_request();
    return is_configured_token($provided_token, [WEB_ADMIN_TOKEN]);
}

function verify_web_admin_token()
{
    if (verify_web_admin_token_silent()) {
        return true;
    }

    json_response(['error' => 'Unauthorized'], 401);
}

function verify_api_key()
{
    if (verify_api_key_silent()) {
        return true;
    }

    log_api('401 UNAUTHORIZED: invalid or missing API credential', 'WARNING');
    json_response(['error' => 'Unauthorized / Token Inválido'], 401);
}

function get_firebase_service_account_path()
{
    if (FIREBASE_SERVICE_ACCOUNT_PATH === '') {
        return null;
    }

    $path = realpath(FIREBASE_SERVICE_ACCOUNT_PATH);
    if ($path === false || !is_file($path) || !is_readable($path)) {
        return null;
    }

    $project_root = realpath(dirname(__DIR__, 2));
    if (
        $project_root !== false
        && ($path === $project_root || strpos($path, rtrim($project_root, DIRECTORY_SEPARATOR) . DIRECTORY_SEPARATOR) === 0)
    ) {
        return null;
    }

    return $path;
}

function get_firebase_project_id($serviceAccountFile = null)
{
    if ($serviceAccountFile === null) {
        $serviceAccountFile = get_firebase_service_account_path();
    }
    if (!is_string($serviceAccountFile) || !is_readable($serviceAccountFile)) {
        return null;
    }

    $contents = file_get_contents($serviceAccountFile);
    if ($contents === false) {
        return null;
    }

    $credentials = json_decode($contents, true);
    $projectId = is_array($credentials) ? ($credentials['project_id'] ?? null) : null;
    return is_string($projectId) && $projectId !== '' ? $projectId : null;
}
