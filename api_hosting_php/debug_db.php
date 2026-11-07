<?php
ini_set('display_errors', '0');
error_reporting(0);

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, private');
header('X-Content-Type-Options: nosniff');

function debug_response($status, $payload) {
    http_response_code($status);
    echo json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    exit;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') {
    header('Allow: GET');
    debug_response(405, ['status' => 'error', 'error' => 'method_not_allowed']);
}

require_once __DIR__ . '/config.php';

$provided_key = $_SERVER['HTTP_X_API_KEY'] ?? '';
if (!defined('API_KEY') || API_KEY === '' || $provided_key === '' || !hash_equals(API_KEY, $provided_key)) {
    debug_response(401, ['status' => 'error', 'error' => 'unauthorized']);
}

$required_config = ['DB_HOST', 'DB_NAME', 'DB_USER', 'DB_PASS', 'DB_DRIVER'];
foreach ($required_config as $constant_name) {
    if (!defined($constant_name)) {
        debug_response(500, [
            'status' => 'error',
            'error' => 'incomplete_database_configuration',
            'missing_setting' => $constant_name,
        ]);
    }
}

$required_columns = [
    'tb_confirmations' => [
        'id', 'uid', 'id_alerta', 'timestamp', 'metodo', 'status', 'location',
        'sector', 'estudiantes_cargo', 'battery', 'received_at', 'processed',
    ],
    'tb_users_status' => [
        'uid', 'role', 'rank', 'first_name', 'last_name', 'initial_grade',
        'device_id', 'device_name', 'active', 'fcm_state', 'is_gatillador',
        'password_hash', 'updated_at',
    ],
];

$result = [
    'status' => 'ok',
    'checks' => [
        'api_key' => ['status' => 'ok'],
        'database_connection' => ['status' => 'pending'],
        'required_schema' => ['status' => 'pending', 'tables' => []],
        'pending_confirmations_query' => ['status' => 'pending'],
        'bulk_status_sync_statement' => ['status' => 'pending'],
    ],
];

try {
    if (!defined('DB_DRIVER') || strtolower(DB_DRIVER) !== 'mysql') {
        debug_response(500, [
            'status' => 'error',
            'error' => 'unsupported_database_driver',
            'expected_driver' => 'mysql',
        ]);
    }

    $dsn = 'mysql:host=' . DB_HOST . ';dbname=' . DB_NAME . ';charset=utf8mb4';
    $pdo = new PDO($dsn, DB_USER, DB_PASS, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
    ]);
    $pdo->query('SELECT 1');
    $result['checks']['database_connection'] = ['status' => 'ok'];
} catch (PDOException $exception) {
    $error_info = $exception->errorInfo ?? [];
    $sql_state = (string)($error_info[0] ?? $exception->getCode());
    $driver_code = isset($error_info[1]) && is_numeric($error_info[1])
        ? (int)$error_info[1]
        : null;

    debug_response(500, [
        'status' => 'error',
        'checks' => [
            'api_key' => ['status' => 'ok'],
            'database_connection' => [
                'status' => 'error',
                'sqlstate' => $sql_state,
                'driver_code' => $driver_code,
                'hint' => 'Check DB_HOST, DB_NAME, DB_USER, DB_PASS and database-user privileges.',
            ],
        ],
    ]);
}

$all_schema_ok = true;
foreach ($required_columns as $table => $columns) {
    try {
        $statement = $pdo->query('SHOW COLUMNS FROM `' . $table . '`');
        $existing_columns = array_column($statement->fetchAll(), 'Field');
        $missing_columns = array_values(array_diff($columns, $existing_columns));
        $table_ok = count($missing_columns) === 0;
        $all_schema_ok = $all_schema_ok && $table_ok;
        $result['checks']['required_schema']['tables'][$table] = [
            'status' => $table_ok ? 'ok' : 'error',
            'missing_columns' => $missing_columns,
        ];
    } catch (PDOException $exception) {
        $all_schema_ok = false;
        $error_info = $exception->errorInfo ?? [];
        $result['checks']['required_schema']['tables'][$table] = [
            'status' => 'error',
            'sqlstate' => (string)($error_info[0] ?? $exception->getCode()),
            'driver_code' => isset($error_info[1]) && is_numeric($error_info[1])
                ? (int)$error_info[1]
                : null,
            'hint' => 'Check that the table exists and that the configured database user can inspect it.',
        ];
    }
}
$result['checks']['required_schema']['status'] = $all_schema_ok ? 'ok' : 'error';

if ($all_schema_ok) {
    try {
        $pdo->query(
            'SELECT c.id, c.uid, c.id_alerta, c.timestamp, c.metodo, c.status, '
            . 'c.location, c.sector, c.estudiantes_cargo, c.battery, '
            . 'u.first_name, u.last_name, u.role '
            . 'FROM tb_confirmations c '
            . 'LEFT JOIN tb_users_status u ON c.uid = u.uid '
            . 'WHERE c.processed = FALSE LIMIT 0'
        );
        $result['checks']['pending_confirmations_query'] = ['status' => 'ok'];
    } catch (PDOException $exception) {
        $error_info = $exception->errorInfo ?? [];
        $result['checks']['pending_confirmations_query'] = [
            'status' => 'error',
            'sqlstate' => (string)($error_info[0] ?? $exception->getCode()),
            'driver_code' => isset($error_info[1]) && is_numeric($error_info[1])
                ? (int)$error_info[1]
                : null,
        ];
    }

    try {
        $pdo->prepare(
            'INSERT INTO tb_users_status '
            . '(uid, role, rank, first_name, last_name, initial_grade, active, '
            . 'fcm_state, is_gatillador, password_hash, updated_at) '
            . 'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NOW()) '
            . 'ON DUPLICATE KEY UPDATE role = VALUES(role), rank = VALUES(rank), '
            . 'first_name = VALUES(first_name), last_name = VALUES(last_name), '
            . 'initial_grade = VALUES(initial_grade), active = VALUES(active), '
            . 'fcm_state = VALUES(fcm_state), is_gatillador = VALUES(is_gatillador), '
            . 'password_hash = IFNULL(VALUES(password_hash), password_hash), updated_at = NOW()'
        );
        $result['checks']['bulk_status_sync_statement'] = ['status' => 'ok'];
    } catch (PDOException $exception) {
        $error_info = $exception->errorInfo ?? [];
        $result['checks']['bulk_status_sync_statement'] = [
            'status' => 'error',
            'sqlstate' => (string)($error_info[0] ?? $exception->getCode()),
            'driver_code' => isset($error_info[1]) && is_numeric($error_info[1])
                ? (int)$error_info[1]
                : null,
        ];
    }
}

if (
    !$all_schema_ok
    || $result['checks']['pending_confirmations_query']['status'] !== 'ok'
    || $result['checks']['bulk_status_sync_statement']['status'] !== 'ok'
) {
    $result['status'] = 'error';
}

debug_response($result['status'] === 'ok' ? 200 : 500, $result);
?>
