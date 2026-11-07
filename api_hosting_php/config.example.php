<?php
ini_set('display_errors', '0');
error_reporting(E_ALL);

function required_env(string $name): string {
    $value = getenv($name);
    if ($value === false || trim($value) === '') {
        error_log("Angel Guardian: required environment variable {$name} is missing.");
        http_response_code(500);
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode(['error' => 'Server configuration is incomplete.']);
        exit;
    }
    return trim($value);
}

define('DB_HOST', getenv('AG_DB_HOST') ?: 'localhost');
define('DB_USER', required_env('AG_DB_USER'));
define('DB_PASS', required_env('AG_DB_PASS'));
define('DB_NAME', required_env('AG_DB_NAME'));
define('DB_DRIVER', getenv('AG_DB_DRIVER') ?: 'mysql');
define('API_VERSION', '2.0');
define('API_KEY', required_env('ANGEL_GUARDIAN_API_KEY'));
define('WEB_ADMIN_TOKEN', required_env('ANGEL_GUARDIAN_WEB_ADMIN_TOKEN'));
define('LOG_FILE', getenv('AG_API_LOG_FILE') ?: __DIR__ . '/api.log');
define('DEBUG_MODE', false);

function get_db() {
    static $pdo = null;
    if ($pdo !== null) {
        return $pdo;
    }

    $dsn = DB_DRIVER === 'pgsql'
        ? "pgsql:host=" . DB_HOST . ";dbname=" . DB_NAME
        : "mysql:host=" . DB_HOST . ";dbname=" . DB_NAME . ";charset=utf8mb4";
    $pdo = new PDO($dsn, DB_USER, DB_PASS, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        PDO::ATTR_EMULATE_PREPARES => false,
    ]);
    return $pdo;
}

function log_api($message, $level = 'INFO') {
    $timestamp = date('Y-m-d H:i:s');
    error_log("[$timestamp] [$level] $message\n", 3, LOG_FILE);
}

function json_response($data, $status_code = 200) {
    http_response_code($status_code);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
}

function verify_api_key() {
    $sync_key = $_SERVER['HTTP_X_API_KEY'] ?? null;
    if ($sync_key !== null && hash_equals(API_KEY, $sync_key)) {
        return true;
    }

    $auth = $_SERVER['HTTP_AUTHORIZATION'] ?? null;
    if ($auth && preg_match('/^Bearer\s+(\S+)$/i', $auth, $matches)
        && hash_equals(WEB_ADMIN_TOKEN, $matches[1])) {
        return true;
    }

    json_response(['error' => 'Unauthorized / Token Inválido'], 401);
}
