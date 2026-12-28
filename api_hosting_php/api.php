<?php
/**
 * API del Buzón de Confirmaciones Angel Guardian v5.4.2
 * 
 * Ruteo optimizado para subcarpetas y dominios.
 */

require_once __DIR__ . '/config.php';

// --- CONFIGURACIÓN DE HORA OFICIAL v7.3.1 ---
date_default_timezone_set('America/Argentina/Buenos_Aires');

header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: GET, POST, OPTIONS, DELETE, PUT, PATCH');
header('Access-Control-Allow-Headers: Content-Type, Authorization, X-API-Key, X-Cron-Token');
header('Content-Type: application/json; charset=utf-8');

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'OPTIONS') { http_response_code(200); exit; }

$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
$request_uri = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH) ?? '/';
$path = rtrim($request_uri, '/');

if ($method !== 'GET' || !match_route('dashboard/global-status', $path)) {
    log_api("HTTP $method $path | IP: " . ($_SERVER['REMOTE_ADDR'] ?? '0.0.0.0'));
}

// Cron routes can dispatch notifications and must never be triggered by GET.
$is_cron_route = (
    match_route('schedules/cron_process', $path)
    || match_route('schedules/cron_heartbeat', $path)
    || match_route('cron/heartbeat', $path)
);
if ($is_cron_route) {
    if ($method !== 'POST') {
        header('Allow: POST');
        json_response(['error' => 'Method not allowed'], 405);
    }

    if (!verify_cron_key_silent()) {
        log_api('401 UNAUTHORIZED cron request from ' . ($_SERVER['REMOTE_ADDR'] ?? 'unknown IP'), 'WARNING');
        json_response(['error' => 'Unauthorized Cron Token'], 401);
    }
} else {
    verify_api_key();
}

/**
 * Función de ruteo flexible:
 * Solo busca que el final de la URL coincida con el endpoint.
 */
function match_route($pattern, $current_path) {
    $regex = '#' . str_replace('/', '\/', $pattern) . '$#';
    return preg_match($regex, $current_path);
}

// --- ROUTER ---

if ($method === 'GET' && match_route('ping', $path)) {
    json_response(['status' => 'pong', 'info' => 'Ruteo Funcional'], 200);
}
elseif ($method === 'GET' && match_route('confirmations/pending', $path)) {
    get_pending_confirmations();
}
elseif ($method === 'POST' && match_route('confirmations/acknowledge', $path)) {
    acknowledge_confirmations();
}
elseif ($method === 'POST' && match_route('confirmations', $path)) {
    receive_confirmation();
}
elseif ($method === 'GET' && match_route('users/status', $path)) {
    get_user_status();
}
elseif ($method === 'POST' && match_route('users/status', $path)) {
    upsert_user_status();
}
elseif ($method === 'POST' && match_route('devices/status', $path)) {
    upsert_device_status();
}
elseif ($method === 'DELETE' && match_route('devices/status', $path)) {
    delete_device_status();
}
elseif ($method === 'DELETE' && match_route('users/status', $path)) {
    delete_user_cloud();
}
elseif ($method === 'POST' && match_route('alerts/sync', $path)) {
    receive_alert();
}
// --- ENDPOINTS DE MAPA HÍBRIDO v8.0 ---
elseif ($method === 'GET' && match_route('geo/profiles', $path)) {
    get_geo_profiles_cloud();
}
elseif ($method === 'POST' && match_route('geo/profiles/import', $path)) {
    import_geo_profile_cloud();
}
elseif ($method === 'GET' && preg_match('#geo/profiles/(\d+)/export$#', $path, $m)) {
    export_geo_profile_cloud(intval($m[1]));
}
elseif ($method === 'POST' && preg_match('#geo/profiles/(\d+)/activate$#', $path, $m)) {
    activate_geo_profile_cloud(intval($m[1]));
}
elseif ($method === 'POST' && match_route('geo/profiles/activate', $path)) {
    activate_geo_profile_cloud(null);
}
elseif ($method === 'PATCH' && preg_match('#geo/profiles/(\d+)$#', $path, $m)) {
    update_geo_profile_cloud(intval($m[1]));
}
elseif ($method === 'DELETE' && preg_match('#geo/profiles/(\d+)$#', $path, $m)) {
    delete_geo_profile_cloud(intval($m[1]));
}
elseif ($method === 'POST' && match_route('geo/profiles', $path)) {
    create_geo_profile_cloud();
}
elseif ($method === 'GET' && match_route('geo/zones', $path)) {
    get_geo_zones_cloud();
}
elseif ($method === 'POST' && match_route('geo/zones', $path)) {
    save_geo_zone_cloud();
}
elseif (($method === 'PATCH' || $method === 'PUT') && preg_match('#geo/zones/(\d+)$#', $path, $m)) {
    update_geo_zone_cloud(intval($m[1]));
}
elseif (($method === 'PATCH' || $method === 'PUT') && match_route('geo/zones', $path)) {
    update_geo_zone_cloud(null);
}
elseif ($method === 'DELETE' && preg_match('#geo/zones/(\d+)$#', $path, $m)) {
    delete_geo_zone_cloud(intval($m[1]));
}
elseif ($method === 'DELETE' && match_route('geo/zones', $path)) {
    delete_geo_zone_cloud(null);
}
elseif ($method === 'POST' && match_route('geo/import', $path)) {
    import_geo_config_cloud();
}
elseif ($method === 'GET' && match_route('geo/export', $path)) {
    export_geo_config_cloud();
}
elseif ($method === 'GET' && (match_route('config/map-keys', $path) || match_route('config/map_keys', $path))) {
    get_map_keys_config_cloud();
}
elseif ($method === 'POST' && match_route('activate', $path)) {
    receive_activation_request();
}
elseif ($method === 'POST' && match_route('activations/revoke', $path)) {
    revoke_activation_code();
}
elseif ($method === 'GET' && match_route('activations/pending', $path)) {
    get_pending_activations();
}
elseif ($method === 'POST' && match_route('activations/acknowledge', $path)) {
    acknowledge_activations();
}
elseif ($method === 'POST' && match_route('schedules/cloud', $path)) {
    create_cloud_schedule();
}
elseif ($method === 'POST' && match_route('schedules/cloud/cancel', $path)) {
    cancel_cloud_schedule();
}
elseif ($method === 'GET' && match_route('schedules/cloud/list', $path)) {
    list_cloud_schedules();
}
elseif ($method === 'POST' && match_route('schedules/cron_process', $path)) {
    process_cloud_schedules();
}
elseif ($method === 'POST' && (match_route('schedules/cron_heartbeat', $path) || match_route('cron/heartbeat', $path))) {
    cron_heartbeat_cloud();
}
elseif ($method === 'POST' && match_route('trigger_all_clear', $path)) {
    remote_all_clear();
}
elseif ($method === 'POST' && match_route('trigger_global_all_clear', $path)) {
    remote_global_all_clear();
}
elseif ($method === 'POST' && (match_route('gatillador/trigger', $path) || match_route('gatillador/send', $path))) {
    relay_alert_to_firebase();
}
elseif ($method === 'POST' && match_route('gatillador/login', $path)) {
    remote_gatillador_login();
}
elseif ($method === 'POST' && match_route('users/status/bulk', $path)) {
    bulk_user_status_sync();
}
elseif ($method === 'GET' && match_route('alerts/pending', $path)) {
    get_pending_alerts();
}
elseif ($method === 'GET' && match_route('alerts/get', $path)) {
    get_alert_by_id();
}
elseif ($method === 'POST' && match_route('alerts/acknowledge', $path)) {
    acknowledge_alerts();
}
elseif ($method === 'POST' && match_route('maintenance/purge', $path)) {
    purge_old_records();
}
elseif ($method === 'GET' && match_route('dashboard/global-status', $path)) {
    get_global_status_cloud();
}
elseif ($method === 'GET' && match_route('dashboard/today-readings', $path)) {
    get_today_readings_cloud();
}
else {
    log_api("404 Not Found: $path", 'WARNING');
    json_response(['error' => 'Not Found', 'path' => $path], 404);
}

// --- FUNCIONES ---

function get_pending_confirmations() {
    try {
        $pdo = get_db();
        $stmt = $pdo->query("SELECT c.id, c.uid, c.id_alerta, c.timestamp, c.metodo, c.status, c.location, c.sector, c.estudiantes_cargo, c.battery, u.first_name, u.last_name, u.role FROM tb_confirmations c LEFT JOIN tb_users_status u ON c.uid = u.uid WHERE c.processed = FALSE ORDER BY c.received_at ASC LIMIT 1000");
        json_response($stmt->fetchAll(), 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function acknowledge_confirmations() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $ids = (is_array($input) && isset($input['confirmation_ids']) && is_array($input['confirmation_ids'])) ? $input['confirmation_ids'] : [];
        if (empty($ids)) json_response(['status' => 'success', 'acknowledged' => 0], 200);
        $pdo = get_db();
        $placeholders = implode(',', array_fill(0, count($ids), '?'));
        $stmt = $pdo->prepare("UPDATE tb_confirmations SET processed = TRUE, processed_at = NOW() WHERE id IN ($placeholders)");
        $stmt->execute($ids);
        json_response(['status' => 'success', 'acknowledged' => $stmt->rowCount()], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function parse_timestamp_ar($iso_str) {
    if (!$iso_str) return date('Y-m-d H:i:s');
    try {
        $dt = new DateTime($iso_str);
        $dt->setTimezone(new DateTimeZone('America/Argentina/Buenos_Aires'));
        return $dt->format('Y-m-d H:i:s');
    } catch (Exception $e) {
        return date('Y-m-d H:i:s');
    }
}

function receive_confirmation() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $payload = (is_array($input) && isset($input['payload']) && is_array($input['payload'])) ? $input['payload'] : null;
        if (!$payload) json_response(['error' => 'Invalid structure'], 400);
        $pdo = get_db();
        $conf_id = 'conf_' . uniqid('', true);

        // Soporte para ambos nombres de campo (compatibilidad total v7.6)
        $alert_id = $payload['id_alerta'] ?? $payload['alertId'] ?? null;
        if (!$alert_id) json_response(['error' => 'Missing alert_id'], 400);

        $formatted_ts = parse_timestamp_ar($payload['timestamp'] ?? null);

        $stmt = $pdo->prepare("INSERT INTO tb_confirmations (id, uid, id_alerta, timestamp, metodo, status, location, sector, estudiantes_cargo, battery, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NOW())");
        $stmt->execute([
            $conf_id,
            $payload['uid'] ?? '',
            $alert_id,
            $formatted_ts,
            $payload['metodo'] ?? 'HOSTING',
            $payload['status'] ?? null,
            $payload['location'] ?? null,
            $payload['sector'] ?? null,
            $payload['estudiantes_cargo'] ?? null,
            $payload['battery'] ?? null
        ]);
        json_response(['status' => 'success', 'confirmation_id' => $conf_id], 201);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function get_user_status() {
    try {
        $uid = $_GET['uid'] ?? null;
        $device_uuid = $_GET['device_uuid'] ?? $_SERVER['HTTP_X_DEVICE_UUID'] ?? null;

        $pdo = get_db();

        // 1. Auto-recuperación por Device UUID si falta el UID en la consulta
        if ((!$uid || $uid === 'ping' || $uid === '') && $device_uuid) {
            $stDev = $pdo->prepare("SELECT uid FROM tb_devices_status WHERE device_uuid = ? AND active = 1 LIMIT 1");
            $stDev->execute([$device_uuid]);
            $devRow = $stDev->fetch();
            if ($devRow && !empty($devRow['uid'])) {
                $uid = $devRow['uid'];
            }
        }

        if (!$uid || $uid === 'ping' || $uid === '') {
            json_response(['error' => 'Missing uid'], 400);
        }

        // --- GOOGLE REVIEWER BYPASS v5.4.2 ---
        if (strtoupper($uid) === 'TEST-717' || strtoupper($uid) === 'GOOGLE-TEST-717') {
            json_response(['status' => 'success', 'data' => [
                'uid' => 'GOOGLE-TEST-717',
                'active' => true,
                'role' => 'personal',
                'first_name' => 'Revisor',
                'last_name' => 'Google',
                'fcm_state' => 'active',
                'lock_fcm' => false,
                'activated' => true,
                'is_authorized' => true
            ]], 200);
        }

        // 2. Obtener estado del usuario
        $stmt = $pdo->prepare("SELECT uid, role, rank, active, fcm_state, is_gatillador, updated_at, first_name, last_name, initial_grade, device_id FROM tb_users_status WHERE uid = ?");
        $stmt->execute([$uid]);
        $row = $stmt->fetch();
        if (!$row) {
            json_response(['status' => 'not_found', 'data' => ['uid' => $uid, 'active' => false, 'fcm_state' => 'blocked', 'lock_fcm' => true, 'activated' => false]], 200);
        }

        $active = (bool)($row['active'] ?? false);
        $fcm_state = strtolower(trim((string)($row['fcm_state'] ?? 'pending')));
        $is_gatillador = (bool)($row['is_gatillador'] ?? false);

        $activated = $device_uuid ? false : $active;
        $is_authorized = $is_gatillador && $active;

        if ($device_uuid) {
            $stDev = $pdo->prepare("SELECT active, is_authorized FROM tb_devices_status WHERE device_uuid = ? AND uid = ?");
            $stDev->execute([$device_uuid, $uid]);
            $devRow = $stDev->fetch();

            if ($devRow) {
                $activated = (bool)$devRow['active'] || $active;
                $is_authorized = (bool)$devRow['is_authorized'] && (bool)$devRow['active'] && $is_gatillador && $active;
            } else {
                $activated = $active;
                $is_authorized = $is_gatillador && $active;
            }
        }

        log_api("GET_USER_STATUS: uid=$uid, device_uuid=$device_uuid -> active=" . ($active ? '1' : '0') . ", activated=" . ($activated ? '1' : '0') . ", role=" . ($row['role'] ?? 'none'));

        json_response(['status' => 'success', 'data' => [
            'uid' => $row['uid'],
            'active' => $active,
            'role' => $row['role'] ?? 'estudiante',
            'user_role' => $row['role'] ?? 'estudiante',
            'rank' => $row['rank'] ?? ($row['role'] ?? ''),
            'cargo' => $row['rank'] ?? ($row['role'] ?? ''),
            'first_name' => $row['first_name'] ?? '',
            'last_name' => $row['last_name'] ?? '',
            'initial_grade' => $row['initial_grade'] ?? '',
            'grade' => $row['initial_grade'] ?? '',
            'fcm_state' => $fcm_state,
            'lock_fcm' => ($fcm_state === 'blocked' || !$active),
            'is_authorized' => $is_authorized,
            'is_gatillador' => $is_gatillador,
            'activated' => $activated,
            'is_crisis_active' => is_crisis_active_cloud($pdo)
        ]], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

/**
 * Determina si hay una crisis activa en la nube hoy (v7.6.4)
 */
function is_crisis_active_cloud($pdo) {
    try {
        $stmt = $pdo->query("SELECT category, message_type FROM tb_alerts
                            WHERE created_at >= CURDATE()
                            AND (category IN ('EMERGENCY', 'SIMULACRO') OR message_type = 'ALL_CLEAR')
                            ORDER BY created_at DESC LIMIT 1");
        $latest = $stmt->fetch();

        if (!$latest) return false;

        return in_array($latest['category'] ?? '', ['EMERGENCY', 'SIMULACRO']);
    } catch (Exception $e) { return false; }
}

function upsert_device_status() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        if (!is_array($input) || empty($input['device_uuid']) || empty($input['uid'])) {
            json_response(['error' => 'device_uuid y uid requeridos'], 400);
        }
        $pdo = get_db();
        $sql = "INSERT INTO tb_devices_status (device_uuid, uid, device_name, active, is_authorized)
                VALUES (?, ?, ?, ?, ?)
                ON DUPLICATE KEY UPDATE
                active = VALUES(active), is_authorized = VALUES(is_authorized), device_name = VALUES(device_name)";
        $stmt = $pdo->prepare($sql);
        $stmt->execute([
            $input['device_uuid'],
            $input['uid'],
            $input['device_name'] ?? null,
            !empty($input['active']) ? 1 : 0,
            !empty($input['is_authorized']) ? 1 : 0
        ]);
        json_response(['status' => 'success'], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function delete_device_status() {
    try {
        $device_uuid = $_GET['device_uuid'] ?? null;
        if (!$device_uuid) json_response(['error' => 'Missing uuid'], 400);
        $pdo = get_db();
        $pdo->prepare("DELETE FROM tb_devices_status WHERE device_uuid = ?")->execute([$device_uuid]);
        json_response(['status' => 'success'], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function upsert_user_status() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        if (!is_array($input) || empty($input['uid'])) {
            json_response(['error' => 'uid requerido'], 400);
        }
        $uid = $input['uid'];
        $pdo = get_db();
        $is_gat = !empty($input['is_gatillador']);

        $sql = "INSERT INTO tb_users_status (uid, role, rank, first_name, last_name, initial_grade, device_id, device_name, active, fcm_state, is_gatillador, password_hash, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NOW())
                ON DUPLICATE KEY UPDATE
                role = VALUES(role), rank = VALUES(rank), first_name = VALUES(first_name), last_name = VALUES(last_name),
                initial_grade = VALUES(initial_grade),
                device_id = VALUES(device_id), device_name = VALUES(device_name), active = VALUES(active), fcm_state = VALUES(fcm_state),
                is_gatillador = VALUES(is_gatillador), password_hash = IFNULL(VALUES(password_hash), password_hash), updated_at = NOW()";

        $stmt = $pdo->prepare($sql);
        $stmt->execute([
            $uid,
            $input['role'] ?? 'estudiante',
            $input['rank'] ?? null,
            $input['first_name'] ?? null,
            $input['last_name'] ?? null,
            $input['initial_grade'] ?? null,
            $input['device_id'] ?? null,
            $input['device_name'] ?? null,
            !empty($input['active']) ? 1 : 0,
            $input['fcm_state'] ?? 'pending',
            $is_gat ? 1 : 0,
            $input['password_hash'] ?? null
        ]);
        json_response(['status' => 'success', 'uid' => $uid], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function bulk_user_status_sync() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $users = (is_array($input) && isset($input['users']) && is_array($input['users'])) ? $input['users'] : [];
        if (empty($users)) {
            json_response(['status' => 'success', 'updated' => 0], 200);
        }

        $pdo = get_db();
        $stmt_usr = $pdo->prepare("INSERT INTO tb_users_status (uid, role, rank, first_name, last_name, initial_grade, active, fcm_state, is_gatillador, password_hash, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NOW()) ON DUPLICATE KEY UPDATE role = VALUES(role), rank = VALUES(rank), first_name = VALUES(first_name), last_name = VALUES(last_name), initial_grade = VALUES(initial_grade), active = VALUES(active), fcm_state = VALUES(fcm_state), is_gatillador = VALUES(is_gatillador), password_hash = IFNULL(VALUES(password_hash), password_hash), updated_at = NOW()");

        $updated_count = 0;
        foreach ($users as $u) {
            if (!is_array($u) || empty($u['uid'])) continue;
            $stmt_usr->execute([
                $u['uid'],
                $u['role'] ?? 'estudiante',
                $u['rank'] ?? null,
                $u['first_name'] ?? '',
                $u['last_name'] ?? '',
                $u['initial_grade'] ?? '',
                !empty($u['active']) ? 1 : 0,
                $u['fcm_state'] ?? 'pending',
                !empty($u['is_gatillador']) ? 1 : 0,
                $u['password_hash'] ?? null
            ]);
            $updated_count++;
        }

        json_response(['status' => 'success', 'updated' => $updated_count], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function receive_alert() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $alert = (is_array($input) && isset($input['alert']) && is_array($input['alert'])) ? $input['alert'] : null;
        if (!$alert || empty($alert['message_id'])) {
            json_response(['error' => 'Payload de alerta invalido'], 400);
        }
        $targets_raw = $input['targets'] ?? null;
        $targets = is_array($targets_raw) ? json_encode($targets_raw) : (is_string($targets_raw) ? $targets_raw : null);
        $pdo = get_db();
        $stmt = $pdo->prepare("INSERT INTO tb_alerts (message_id, title, body, category, message_type, sender_name, sender_role, targets, created_at, processed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NOW(), 1) ON DUPLICATE KEY UPDATE title = VALUES(title), body = VALUES(body), category = VALUES(category), targets = VALUES(targets), sender_name = VALUES(sender_name), sender_role = VALUES(sender_role)");
        $category = $alert['category'] ?? $alert['type'] ?? 'OPERATIONAL';
        $message_type = $alert['type'] ?? $alert['category'] ?? $category;
        $stmt->execute([
            $alert['message_id'],
            $alert['title'] ?? 'Alerta Servidor',
            $alert['body'] ?? $alert['message'] ?? '',
            $category,
            $message_type,
            $alert['sender_name'] ?? 'Servidor Central',
            $alert['sender_role'] ?? 'Administración',
            $targets
        ]);
        json_response(['status' => 'success', 'message_id' => $alert['message_id']], 201);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function receive_activation_request() {
    try {
        $raw_input = file_get_contents('php://input');
        log_api("ACTIVATION REQUEST | RAW INPUT: " . substr($raw_input, 0, 300), "INFO");
        $input = json_decode($raw_input, true);
        if (!is_array($input)) {
            log_api("ACTIVATION ERROR | JSON Invalido", "WARNING");
            json_response(['error' => 'JSON inválido'], 400);
        }

        // --- COMPATIBILIDAD v5.9.6 ---
        $uid = $input['uid'] ?? $input['user_id'] ?? null;
        $code = $input['code'] ?? null;
        $uuid = $input['device_uuid'] ?? null;
        $auto_approve = isset($input['auto_approve']) ? (bool)$input['auto_approve'] : true;

        log_api("ACTIVATION PARSED | UID: $uid | CODE: $code | UUID: $uuid", "INFO");

        if (!$uid || !$code || !$uuid) {
            $missing = [];
            if (!$uid) $missing[] = 'uid/user_id';
            if (!$code) $missing[] = 'code';
            if (!$uuid) $missing[] = 'device_uuid';
            log_api("ACTIVATION ERROR | Faltan datos: " . implode(', ', $missing), "WARNING");
            json_response(['error' => 'Datos incompletos. Faltan: ' . implode(', ', $missing)], 400);
        }

        $pdo = get_db();

        $ip_client = $_SERVER['REMOTE_ADDR'] ?? '0.0.0.0';

        $stLimit = $pdo->prepare("SELECT attempts, block_level, block_until, TIMESTAMPDIFF(SECOND, NOW(), block_until) as wait_sec FROM tb_activation_rate_limit WHERE ip = ?");
        $stLimit->execute([$ip_client]);
        $limitRow = $stLimit->fetch();

        if ($limitRow && $limitRow['wait_sec'] !== null && $limitRow['wait_sec'] > 0) {
            $wait_sec = (int)$limitRow['wait_sec'];
            json_response(['error' => "Demasiados intentos fallidos de activación. Por seguridad, su IP ha sido pausada temporalmente. Por favor espere {$wait_sec} segundos antes de reintentar."], 429);
        }

        $stUsed = $pdo->prepare("SELECT id FROM tb_activations_used WHERE uid = ? AND code = ? AND device_uuid != ?");
        $stUsed->execute([$uid, $code, $uuid]);
        if ($stUsed->fetch()) {
            $current_attempts = $limitRow ? ((int)$limitRow['attempts'] + 1) : 1;
            $block_level = $limitRow ? (int)$limitRow['block_level'] : 0;
            if ($current_attempts >= 10) {
                $block_level = min($block_level + 1, 3);
                $penalty_minutes = ($block_level == 1) ? 2 : (($block_level == 2) ? 10 : 30);
                $pdo->prepare("INSERT INTO tb_activation_rate_limit (ip, attempts, block_level, last_attempt, block_until) VALUES (?, 0, ?, NOW(), DATE_ADD(NOW(), INTERVAL ? MINUTE)) ON DUPLICATE KEY UPDATE attempts = 0, block_level = ?, last_attempt = NOW(), block_until = DATE_ADD(NOW(), INTERVAL ? MINUTE)")->execute([$ip_client, $block_level, $penalty_minutes, $block_level, $penalty_minutes]);
            } else {
                $pdo->prepare("INSERT INTO tb_activation_rate_limit (ip, attempts, block_level, last_attempt) VALUES (?, ?, ?, NOW()) ON DUPLICATE KEY UPDATE attempts = ?, last_attempt = NOW()")->execute([$ip_client, $current_attempts, $block_level, $current_attempts]);
            }
            json_response(['error' => 'Este código de activación ya fue utilizado previamente. Solicite un nuevo código.'], 400);
        }

        $pdo->prepare("UPDATE tb_activation_rate_limit SET attempts = 0, block_until = NULL WHERE ip = ?")->execute([$ip_client]);
        $stMark = $pdo->prepare("INSERT INTO tb_activations_used (uid, code, device_uuid, used_at) VALUES (?, ?, ?, NOW()) ON DUPLICATE KEY UPDATE used_at = NOW()");
        $stMark->execute([$uid, $code, $uuid]);

        $stUserRole = $pdo->prepare("SELECT first_name, last_name, role, is_gatillador FROM tb_users_status WHERE uid = ?");
        $stUserRole->execute([$uid]);
        $userRow = $stUserRole->fetch();

        $real_role = (is_array($userRow) && !empty($userRow['role'])) ? $userRow['role'] : ($input['role'] ?? 'estudiante');
        $is_gatillador_user = ($userRow && (int)($userRow['is_gatillador'] ?? 0) === 1) || (strtolower($real_role) === 'gatillador');

        if (!$userRow) {
            $stInsUsr = $pdo->prepare("INSERT INTO tb_users_status (uid, role, active, updated_at) VALUES (?, ?, 1, NOW()) ON DUPLICATE KEY UPDATE active = 1, updated_at = NOW()");
            $stInsUsr->execute([$uid, $real_role]);
        }

        $sql = "INSERT INTO tb_activations (id, uid, code, device_uuid, fcm_token, role, received_at, processed)
                VALUES (?, ?, ?, ?, ?, ?, NOW(), 0)
                ON DUPLICATE KEY UPDATE
                code = VALUES(code),
                fcm_token = VALUES(fcm_token),
                role = VALUES(role),
                received_at = NOW(),
                processed = 0";

        $stmt = $pdo->prepare($sql);
        $stmt->execute([
            'act_'.uniqid(),
            $uid,
            $code,
            $uuid,
            $input['fcm_token'] ?? '',
            $real_role
        ]);

        if ($auto_approve) {
            $is_auth = $is_gatillador_user ? 1 : 0;
            $stDev = $pdo->prepare("INSERT INTO tb_devices_status (device_uuid, uid, device_name, active, is_authorized)
                                    VALUES (?, ?, ?, 1, ?)
                                    ON DUPLICATE KEY UPDATE active = 1, is_authorized = ?");
            $stDev->execute([
                $uuid,
                $uid,
                $input['device_name'] ?? 'Dispositivo Móvil',
                $is_auth,
                $is_auth
            ]);

            $fcm_token = $input['fcm_token'] ?? '';
            if (!empty($fcm_token) && $fcm_token !== 'PENDING_TOKEN') {
                try {
                    $first_name = (is_array($userRow) && !empty($userRow['first_name'])) ? $userRow['first_name'] : 'Usuario';

                    $service_account_file = get_firebase_service_account_path();
                    if ($service_account_file !== null) {
                        $fcm_payload = [
                            'message_id' => 'ACT-WELCOME-' . $uid,
                            'type' => 'ACTIVATION_SUCCESS',
                            'category' => 'SISTEMA',
                            'title' => '¡Sincronización Exitosa!',
                            'message' => "Bienvenido al sistema institucional, $first_name.",
                            'uid' => $uid,
                            'user_name' => $first_name,
                            'user_role' => $real_role,
                            'is_gatillador' => $is_gatillador_user ? 'true' : 'false',
                            'is_authorized' => $is_gatillador_user ? 'true' : 'false'
                        ];
                        send_fcm_v1_message($fcm_token, '¡Sincronización Exitosa!', "Bienvenido al sistema institucional, $first_name.", $fcm_payload, $service_account_file);
                    }
                } catch (Throwable $e) { log_api("Error FCM bienvenida Nube: " . $e->getMessage(), 'WARNING'); }
            }
        }

        $display_name = is_array($userRow) ? trim(($userRow['first_name'] ?? '') . ' ' . ($userRow['last_name'] ?? '')) : 'Usuario';
        if (empty($display_name)) $display_name = 'Usuario';

        json_response([
            'status' => 'success',
            'message' => 'Dispositivo registrado e inicio de activación completado',
            'data' => [
                'uid' => $uid,
                'user_name' => $display_name,
                'first_name' => $userRow['first_name'] ?? '',
                'last_name' => $userRow['last_name'] ?? '',
                'user_role' => $real_role,
                'role' => $real_role,
                'rank' => $userRow['rank'] ?? ($real_role ?? ''),
                'cargo' => $userRow['rank'] ?? ($real_role ?? ''),
                'grade' => $userRow['initial_grade'] ?? '',
                'initial_grade' => $userRow['initial_grade'] ?? '',
                'device_id' => 1,
                'is_gatillador' => (bool)$is_gatillador_user
            ]
        ], 200);
    } catch (Throwable $e) {
        log_api("Error en activacion: " . $e->getMessage(), 'ERROR');
        json_response(['error' => 'Error 500: ' . $e->getMessage()], 500);
    }
}

function get_pending_activations() {
    try {
        $pdo = get_db();
        $stmt = $pdo->query("SELECT id, uid, code, device_uuid, fcm_token, role, received_at FROM tb_activations WHERE processed = FALSE ORDER BY received_at ASC LIMIT 100");
        json_response($stmt->fetchAll(), 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function acknowledge_activations() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $ids = (is_array($input) && isset($input['activation_ids']) && is_array($input['activation_ids'])) ? $input['activation_ids'] : [];
        if (empty($ids)) json_response(['status' => 'success'], 200);
        $pdo = get_db();
        $placeholders = implode(',', array_fill(0, count($ids), '?'));
        $stmt = $pdo->prepare("UPDATE tb_activations SET processed = TRUE, processed_at = NOW() WHERE id IN ($placeholders)");
        $stmt->execute($ids);
        json_response(['status' => 'success', 'acknowledged' => $stmt->rowCount()], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function revoke_activation_code() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $uid = (is_array($input) && isset($input['uid'])) ? $input['uid'] : null;
        $code = (is_array($input) && isset($input['code'])) ? $input['code'] : null;

        if (!$uid || !$code) {
            json_response(['error' => 'UID y Código requeridos para revocar.'], 400);
        }

        $pdo = get_db();
        $stRev = $pdo->prepare("INSERT INTO tb_activations_used (uid, code, device_uuid, used_at) VALUES (?, ?, 'REVOKED_BY_ADMIN', NOW()) ON DUPLICATE KEY UPDATE device_uuid = 'REVOKED_BY_ADMIN', used_at = NOW()");
        $stRev->execute([$uid, $code]);

        json_response(['status' => 'success', 'message' => "Código $code revocado exitosamente."], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function delete_user_cloud() {
    try {
        $uid = $_GET['uid'] ?? null;
        if (!$uid) json_response(['error' => 'uid requerido'], 400);
        $pdo = get_db();
        $pdo->prepare("DELETE FROM tb_users_status WHERE uid = ?")->execute([$uid]);
        $pdo->prepare("DELETE FROM tb_activations WHERE uid = ?")->execute([$uid]);
        json_response(['status' => 'success'], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function create_cloud_schedule() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        if (!is_array($input)) {
            json_response(['error' => 'El cuerpo JSON no es válido.'], 400);
        }
        foreach (['title', 'message', 'category', 'send_at'] as $field) {
            if (isset($input[$field]) && !is_string($input[$field])) {
                json_response(['error' => "El campo {$field} debe ser texto."], 400);
            }
        }
        $title = trim($input['title'] ?? '');
        $message = trim($input['message'] ?? '');
        $category = strtoupper(trim($input['category'] ?? 'OPERATIONAL'));
        $targets = $input['targets'] ?? null;
        $send_at = trim($input['send_at'] ?? '');

        if (!is_array($targets) || !$targets || count($targets) > 3) {
            json_response(['error' => 'Selecciona al menos un destinatario válido.'], 400);
        }
        $target_aliases = [
            'estudiante' => 'estudiante',
            'estudiantes' => 'estudiante',
            'students' => 'estudiante',
            'personal' => 'personal',
            'staff' => 'personal',
            'familia' => 'familia',
            'familias' => 'familia',
            'familiar' => 'familia',
            'families' => 'familia',
        ];
        $normalized_targets = [];
        foreach ($targets as $target) {
            if (!is_string($target)) {
                json_response(['error' => 'La audiencia contiene un destinatario inválido.'], 400);
            }
            $key = strtolower(trim($target));
            if (!isset($target_aliases[$key])) {
                json_response(['error' => 'La audiencia contiene un destinatario no permitido.'], 400);
            }
            $normalized_targets[$target_aliases[$key]] = true;
        }
        $targets = array_keys($normalized_targets);

        if (!in_array($category, ['OPERATIONAL', 'EMERGENCY', 'SIMULACRO'], true)) {
            json_response(['error' => 'La categoría de alerta no está permitida.'], 400);
        }
        if (!$title) {
            if ($category === 'EMERGENCY') $title = '🔴 ALERTA DE EMERGENCIA ESCOLAR';
            elseif ($category === 'SIMULACRO') $title = '🟣 SIMULACRO INSTITUCIONAL';
            else $title = '🟠 AVISO OPERATIVO URGENTE';
        }

        if (!$message || !$send_at) {
            json_response(['error' => 'Faltan campos obligatorios (message, send_at).'], 400);
        }
        $text_length = function_exists('mb_strlen') ? mb_strlen($message, 'UTF-8') : strlen($message);
        if ($text_length > 500) {
            json_response(['error' => 'El mensaje no puede superar los 500 caracteres.'], 400);
        }
        $title_length = function_exists('mb_strlen') ? mb_strlen($title, 'UTF-8') : strlen($title);
        if ($title_length > 255) {
            json_response(['error' => 'El título no puede superar los 255 caracteres.'], 400);
        }
        $scheduled_at = DateTimeImmutable::createFromFormat(
            '!Y-m-d H:i:s',
            $send_at,
            new DateTimeZone('America/Argentina/Buenos_Aires')
        );
        $date_errors = DateTimeImmutable::getLastErrors();
        if (
            $scheduled_at === false
            || ($date_errors !== false && ($date_errors['warning_count'] > 0 || $date_errors['error_count'] > 0))
            || $scheduled_at->format('Y-m-d H:i:s') !== $send_at
            || $scheduled_at <= new DateTimeImmutable('now', new DateTimeZone('America/Argentina/Buenos_Aires'))
        ) {
            json_response(['error' => 'La fecha debe ser futura y usar el formato AAAA-MM-DD HH:MM:SS.'], 400);
        }

        $pdo = get_db();
        $stmt = $pdo->prepare("INSERT INTO tb_cloud_schedules (title, message, category, targets, send_at, processed, created_at) VALUES (?, ?, ?, ?, ?, 0, NOW())");
        $stmt->execute([$title, $message, $category, json_encode($targets), $send_at]);

        json_response([
            'status' => 'success',
            'message' => 'Alerta programada exitosamente en la Nube PHP.',
            'schedule_id' => $pdo->lastInsertId()
        ], 200);
    } catch (Exception $e) {
        json_response(['error' => $e->getMessage()], 500);
    }
}

function cancel_cloud_schedule() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $schedule_id = (is_array($input) && isset($input['id'])) ? $input['id'] : null;
        $pdo = get_db();

        if ($schedule_id) {
            $stmt = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 2, processed_at = NOW() WHERE id = ?");
            $stmt->execute([$schedule_id]);
        } else {
            $stmt = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 2, processed_at = NOW() WHERE processed = 0");
            $stmt->execute();
        }

        json_response([
            'status' => 'success',
            'message' => 'Programación en Nube cancelada exitosamente.'
        ], 200);
    } catch (Exception $e) {
        json_response(['error' => $e->getMessage()], 500);
    }
}

function list_cloud_schedules() {
    try {
        $pdo = get_db();
        $stmt = $pdo->query("SELECT id, title, message, category, targets, send_at, created_at FROM tb_cloud_schedules WHERE processed = 0 ORDER BY send_at ASC");
        $schedules = $stmt->fetchAll(PDO::FETCH_ASSOC);

        json_response([
            'status' => 'success',
            'data' => $schedules
        ], 200);
    } catch (Exception $e) {
        json_response(['error' => $e->getMessage()], 500);
    }
}

function process_cloud_schedules() {
    $pdo = null;
    $lock_acquired = false;
    try {
        $pdo = get_db();
        $lock_stmt = $pdo->query("SELECT GET_LOCK('angel_guardian_cloud_schedule_processor', 0)");
        $lock_acquired = (int)$lock_stmt->fetchColumn() === 1;
        if (!$lock_acquired) {
            json_response(['status' => 'busy', 'processed_count' => 0], 200);
        }

        $pdo->exec("UPDATE tb_cloud_schedules SET processed = 0, processed_at = NULL WHERE processed = 3");
        $stmt = $pdo->prepare("SELECT id, title, message, category, targets, send_at FROM tb_cloud_schedules WHERE processed = 0 AND send_at <= NOW() ORDER BY send_at ASC LIMIT 10");
        $stmt->execute();
        $schedules = $stmt->fetchAll(PDO::FETCH_ASSOC);

        $processed_count = 0;
        $failed_count = 0;
        foreach ($schedules as $sched) {
            $id = $sched['id'];
            $title = $sched['title'];
            $body = $sched['message'];
            $category = $sched['category'];
            $claim = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 3 WHERE id = ? AND processed = 0");
            $claim->execute([$id]);
            if ($claim->rowCount() !== 1) {
                continue;
            }

            $targets_arr = json_decode($sched['targets'] ?? '[]', true);
            if (!is_array($targets_arr) || !$targets_arr) {
                error_log("Angel Guardian: cloud schedule {$id} has an invalid or empty audience.");
                $release = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 2, processed_at = NOW() WHERE id = ? AND processed = 3");
                $release->execute([$id]);
                $failed_count++;
                continue;
            }

            $topics_arr = resolve_fcm_topics($targets_arr);
            if (empty($topics_arr)) {
                error_log("Angel Guardian: cloud schedule {$id} has an unsupported audience.");
                $release = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 2, processed_at = NOW() WHERE id = ? AND processed = 3");
                $release->execute([$id]);
                $failed_count++;
                continue;
            }

            $service_account_file = get_firebase_service_account_path();
            $project_id = get_firebase_project_id($service_account_file);
            $access_token = get_fcm_access_token($service_account_file);
            $all_targets_sent = (bool)$access_token && $project_id !== null;
            if (!$access_token || $project_id === null) {
                error_log("Angel Guardian: Firebase credentials or project ID unavailable for cloud schedule {$id}.");
            } else {
                $fcm_url = 'https://fcm.googleapis.com/v1/projects/' . rawurlencode($project_id) . '/messages:send';

                foreach ($topics_arr as $topic) {
                    $ttl_sec = (strtoupper($category) === 'OPERATIONAL' || strtoupper($category) === 'AVISO') ? '172800s' : '86400s';
                    $fcm_payload = [
                        'message' => [
                            'topic' => $topic,
                            'data' => [
                                'message_id' => 'CLOUD-SCHED-' . $id,
                                'title' => $title,
                                'message' => $body,
                                'category' => $category,
                                'type' => 'SCHEDULED_ALERT',
                                'source' => 'CLOUD_RELAY',
                                'sent_time' => date('c')
                            ],
                            'android' => ['priority' => 'high', 'ttl' => $ttl_sec]
                        ]
                    ];

                    $ch = curl_init();
                    curl_setopt($ch, CURLOPT_URL, $fcm_url);
                    curl_setopt($ch, CURLOPT_POST, true);
                    curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($fcm_payload));
                    curl_setopt($ch, CURLOPT_HTTPHEADER, [
                        'Authorization: Bearer ' . $access_token,
                        'Content-Type: application/json'
                    ]);
                    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
                    curl_setopt($ch, CURLOPT_CONNECTTIMEOUT, 5);
                    curl_setopt($ch, CURLOPT_TIMEOUT, 20);
                    $response_body = curl_exec($ch);
                    $curl_error = curl_error($ch);
                    $http_status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
                    curl_close($ch);

                    if ($response_body === false || $http_status < 200 || $http_status >= 300) {
                        $all_targets_sent = false;
                        error_log(
                            "Angel Guardian: FCM send failed for cloud schedule {$id} "
                            . "(HTTP {$http_status}; " . ($curl_error ?: 'provider rejection') . ")."
                        );
                    }
                }
            }

            if ($all_targets_sent) {
                $stUp = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 1, processed_at = NOW() WHERE id = ? AND processed = 3");
                $stUp->execute([$id]);
                $processed_count++;
            } else {
                $stUp = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 0, processed_at = NULL WHERE id = ? AND processed = 3");
                $stUp->execute([$id]);
                $failed_count++;
            }
        }

        $pdo->query("SELECT RELEASE_LOCK('angel_guardian_cloud_schedule_processor')");
        $lock_acquired = false;
        json_response([
            'status' => $failed_count ? 'partial' : 'success',
            'processed_count' => $processed_count,
            'failed_count' => $failed_count,
        ], 200);
    } catch (Exception $e) {
        if ($lock_acquired && $pdo instanceof PDO) {
            $pdo->query("SELECT RELEASE_LOCK('angel_guardian_cloud_schedule_processor')");
        }
        error_log("Angel Guardian: cloud schedule processing failed: " . get_class($e));
        json_response(['error' => 'No se pudieron procesar las programaciones.'], 500);
    }
}

function relay_alert_to_firebase() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $uid = (is_array($input) && isset($input['uid'])) ? $input['uid'] : null;
        $targets = (is_array($input) && isset($input['targets']) && is_array($input['targets'])) ? $input['targets'] : [];
        $alert = (is_array($input) && isset($input['alert']) && is_array($input['alert'])) ? $input['alert'] : null;

        if (!$uid || empty($targets) || !$alert) {
            json_response(['error' => 'UID, targets y alert son requeridos'], 400);
        }

        $pdo = get_db();
        $stmt = $pdo->prepare("SELECT active, is_gatillador, first_name, last_name, role FROM tb_users_status WHERE uid = ?");
        $stmt->execute([$uid]);
        $user = $stmt->fetch();

        if (!$user || !empty($user['active']) === false || !empty($user['is_gatillador']) === false) {
            json_response(['error' => 'No autorizado para disparar alertas'], 403);
        }

        $msg_id = $alert['message_id'] ?? ('MSG-' . uniqid());
        $title = $alert['title'] ?? 'Alerta Móvil';
        $alert_msg = $alert['message'] ?? $alert['body'] ?? '';
        $category = $alert['category'] ?? $alert['type'] ?? 'EMERGENCY';
        $message_type = $alert['type'] ?? $alert['category'] ?? $category;
        $sender_name = trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? '')) ?: ($alert['sender_name'] ?? 'Gatillador Móvil');
        $sender_role = $user['role'] ?? ($alert['sender_role'] ?? 'Gatillador');

        // Guardar registro de la alerta en tb_alerts para recolección y peritaje en Servidor Python
        $stmt_ins = $pdo->prepare("INSERT INTO tb_alerts (message_id, title, body, category, message_type, sender_name, sender_role, targets, created_at, processed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NOW(), 0) ON DUPLICATE KEY UPDATE title = VALUES(title), body = VALUES(body), category = VALUES(category), targets = VALUES(targets), sender_name = VALUES(sender_name), sender_role = VALUES(sender_role)");
        $stmt_ins->execute([
            $msg_id,
            $title,
            $alert_msg,
            $category,
            $message_type,
            $sender_name,
            $sender_role,
            json_encode($targets)
        ]);

        $service_account_file = get_firebase_service_account_path();
        if ($service_account_file === null) {
            json_response(['error' => 'Servidor de nube mal configurado'], 500);
        }

        $access_token = get_fcm_access_token($service_account_file);
        if (!$access_token) {
            json_response(['error' => 'Error de autenticación con Google'], 500);
        }

        $service_key_raw = file_get_contents($service_account_file);
        $service_key_json = json_decode($service_key_raw, true);
        $project_id = is_array($service_key_json) ? ($service_key_json['project_id'] ?? null) : null;
        if (!$project_id) {
            json_response(['error' => 'serviceAccountKey no contiene project_id'], 500);
        }

        $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

        $results = [];
        $resolved_topics = resolve_fcm_topics($targets);

        foreach ($resolved_topics as $topic) {
            $ttl_sec = (strtoupper($category) === 'OPERATIONAL' || strtoupper($category) === 'AVISO') ? '172800s' : '86400s';
            $payload = [
                'message' => [
                    'topic' => $topic,
                    'data' => [
                        'message_id' => $msg_id,
                        'title' => $title,
                        'message' => $alert_msg,
                        'category' => $category,
                        'sender_name' => $sender_name,
                        'sender_role' => $sender_role,
                        'sent_time' => date('c'),
                        'source' => 'CLOUD_RELAY'
                    ],
                    'android' => ['priority' => 'high', 'ttl' => $ttl_sec]
                ]
            ];

            $ch = curl_init();
            curl_setopt($ch, CURLOPT_URL, $url);
            curl_setopt($ch, CURLOPT_POST, true);
            curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
            curl_setopt($ch, CURLOPT_HTTPHEADER, ['Authorization: Bearer ' . $access_token, 'Content-Type: application/json']);
            curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($payload));
            $res_raw = curl_exec($ch);
            $status = curl_getinfo($ch, CURLINFO_HTTP_CODE);
            curl_close($ch);
            $results[$topic] = ($status === 200);
        }

        json_response(['status' => 'success', 'results' => $results], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function remote_all_clear() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $uid = (is_array($input) && isset($input['uid'])) ? $input['uid'] : null;
        $message_id = (is_array($input) && isset($input['message_id'])) ? $input['message_id'] : null;

        if (!$uid || !$message_id) json_response(['error' => 'UID and message_id required'], 400);

        $pdo = get_db();
        $st = $pdo->prepare("SELECT active, is_gatillador FROM tb_users_status WHERE uid = ?");
        $st->execute([$uid]);
        $user = $st->fetch();
        if (!$user || empty($user['active']) || empty($user['is_gatillador'])) json_response(['error' => 'No autorizado'], 403);

        $stA = $pdo->prepare("SELECT title, targets FROM tb_alerts WHERE message_id = ?");
        $stA->execute([$message_id]);
        $alert = $stA->fetch();
        if (!$alert) json_response(['error' => 'Alerta no encontrada'], 404);

        $targets = json_decode($alert['targets'] ?? '[]', true) ?: ['estudiantes', 'personal'];

        $service_account_file = get_firebase_service_account_path();
        if ($service_account_file === null) json_response(['error' => 'Configuracion FCM faltante'], 500);

        $access_token = get_fcm_access_token($service_account_file);
        $service_key_json = json_decode(file_get_contents($service_account_file), true);
        $project_id = is_array($service_key_json) ? ($service_key_json['project_id'] ?? null) : null;
        if (!$access_token || !$project_id) json_response(['error' => 'Error de autenticación FCM'], 500);

        $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

        $alert_title = $alert['title'] ?? 'Alerta';
        $is_simulacro = (stripos($alert_title, 'SIMULACRO') !== false);

        if ($is_simulacro) {
            $title = "🟣 SIMULACRO FINALIZADO";
            $body = "El ejercicio de entrenamiento '{$alert_title}' ha concluido con éxito. Se retoman las actividades normales. Gracias por su participación.";
        } else {
            $title = "✅ PROTOCOLO FINALIZADO - TODO DESPEJADO";
            $body = "La situación de alerta '{$alert_title}' ha concluido satisfactoriamente. Se retorna a la actividad normal en el establecimiento bajo indicación directiva.";
        }

        $results = [];
        $topics = resolve_fcm_topics($targets);
        foreach ($topics as $topic) {
            $payload = [
                'message' => [
                    'topic' => $topic,
                    'data' => [
                        'message_id' => 'CLEAR-' . uniqid(),
                        'title' => $title,
                        'message' => $body,
                        'category' => 'SYSTEM',
                        'type' => 'ALL_CLEAR',
                        'reference_id' => $message_id,
                        'sent_time' => date('c'),
                        'source' => 'CLOUD_ALL_CLEAR'
                    ],
                    'android' => ['priority' => 'high']
                ]
            ];

            $ch = curl_init();
            curl_setopt($ch, CURLOPT_URL, $url);
            curl_setopt($ch, CURLOPT_POST, true);
            curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
            curl_setopt($ch, CURLOPT_HTTPHEADER, ['Authorization: Bearer ' . $access_token, 'Content-Type: application/json']);
            curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($payload));
            $res = curl_exec($ch);
            $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
            curl_close($ch);
            $results[$topic] = ($code === 200);
        }

        json_response(['status' => 'success', 'results' => $results], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function remote_global_all_clear() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $uid = (is_array($input) && isset($input['uid'])) ? $input['uid'] : null;

        if (!$uid) json_response(['error' => 'UID required'], 400);

        $pdo = get_db();
        $st = $pdo->prepare("SELECT active, is_gatillador FROM tb_users_status WHERE uid = ?");
        $st->execute([$uid]);
        $user = $st->fetch();
        if (!$user || empty($user['active']) || empty($user['is_gatillador'])) json_response(['error' => 'No autorizado'], 403);

        $targets = ['estudiantes', 'personal', 'familia'];

        $service_account_file = get_firebase_service_account_path();
        if ($service_account_file === null) {
            json_response(['error' => 'Configuracion FCM faltante'], 500);
        }
        $access_token = get_fcm_access_token($service_account_file);
        $service_key_json = json_decode(file_get_contents($service_account_file), true);
        $project_id = is_array($service_key_json) ? ($service_key_json['project_id'] ?? null) : null;
        if (!$access_token || !$project_id) json_response(['error' => 'Error de autenticación FCM'], 500);

        $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

        $stA = $pdo->query("SELECT title, category FROM tb_alerts WHERE created_at >= CURDATE() AND category IN ('EMERGENCY', 'SIMULACRO') ORDER BY created_at DESC LIMIT 1");
        $latestAlert = $stA->fetch();

        $is_simulacro = is_array($latestAlert) && (
            (isset($latestAlert['title']) && stripos($latestAlert['title'], 'SIMULACRO') !== false) ||
            (isset($latestAlert['category']) && stripos($latestAlert['category'], 'SIMULACRO') !== false)
        );

        if ($is_simulacro) {
            $title = "🟣 SIMULACRO FINALIZADO";
            $body = "El ejercicio de entrenamiento ha concluido con éxito. Todas las actividades retoman su curso normal. Gracias por su colaboración.";
        } else {
            $title = "✅ PROTOCOLO FINALIZADO - TODO DESPEJADO";
            $body = "La situación de alerta ha concluido satisfactoriamente. Se retorna a la actividad normal en el establecimiento bajo indicación directiva.";
        }

        $results = [];
        $topics = resolve_fcm_topics($targets);
        foreach ($topics as $topic) {
            $payload = [
                'message' => [
                    'topic' => $topic,
                    'data' => [
                        'message_id' => 'CLEAR-GLOBAL-' . uniqid(),
                        'title' => $title,
                        'message' => $body,
                        'category' => 'SYSTEM',
                        'type' => 'ALL_CLEAR',
                        'sent_time' => date('c'),
                        'source' => 'CLOUD_ALL_CLEAR'
                    ],
                    'android' => ['priority' => 'high']
                ]
            ];

            $ch = curl_init();
            curl_setopt($ch, CURLOPT_URL, $url);
            curl_setopt($ch, CURLOPT_POST, true);
            curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
            curl_setopt($ch, CURLOPT_HTTPHEADER, ['Authorization: Bearer ' . $access_token, 'Content-Type: application/json']);
            curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($payload));
            $res = curl_exec($ch);
            $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
            curl_close($ch);
            $results[$topic] = ($code === 200);
        }

        json_response(['status' => 'success', 'results' => $results], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function get_fcm_access_token($key_file = null) {
    if (!$key_file) {
        $key_file = get_firebase_service_account_path();
    }
    if (!is_string($key_file) || !is_readable($key_file)) return null;
    $data = json_decode(file_get_contents($key_file), true);
    if (!is_array($data) || empty($data['client_email']) || empty($data['private_key'])) {
        error_log("Angel Guardian: Firebase service account file is invalid.");
        return null;
    }
    $header = json_encode(['alg' => 'RS256', 'typ' => 'JWT']);
    $now = time();
    $payload = json_encode([
        'iss' => $data['client_email'],
        'scope' => 'https://www.googleapis.com/auth/firebase.messaging',
        'aud' => 'https://oauth2.googleapis.com/token',
        'exp' => $now + 3600,
        'iat' => $now
    ]);
    $encode = function($data) { return str_replace(['+', '/', '='], ['-', '_', ''], base64_encode($data)); };
    $jwt_base = $encode($header) . "." . $encode($payload);
    if (!openssl_sign($jwt_base, $signature, $data['private_key'], 'sha256')) return null;
    $jwt = $jwt_base . "." . $encode($signature);
    $ch = curl_init();
    curl_setopt($ch, CURLOPT_URL, 'https://oauth2.googleapis.com/token');
    curl_setopt($ch, CURLOPT_POST, true);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_POSTFIELDS, http_build_query(['grant_type' => 'urn:ietf:params:oauth:grant-type:jwt-bearer', 'assertion' => $jwt]));
    curl_setopt($ch, CURLOPT_CONNECTTIMEOUT, 5);
    curl_setopt($ch, CURLOPT_TIMEOUT, 15);
    $response = curl_exec($ch);
    $http_status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $curl_error = curl_error($ch);
    curl_close($ch);
    if ($response === false || $http_status < 200 || $http_status >= 300) {
        error_log(
            "Angel Guardian: Firebase token request failed "
            . "(HTTP {$http_status}; " . ($curl_error ?: 'provider rejection') . ")."
        );
        return null;
    }
    return json_decode($response, true)['access_token'] ?? null;
}

/**
 * Resolución unificada de canales/tópicos FCM canónicos en singular.
 */
function resolve_fcm_topics($targets) {
    if (!is_array($targets)) {
        $targets = [$targets];
    }
    $resolved = [];
    foreach ($targets as $target) {
        $t = strtolower(trim((string)$target));
        if (in_array($t, ['estudiantes', 'estudiante', 'alumnos', 'alumno'])) {
            $resolved[] = 'alerts_estudiante';
        } elseif (in_array($t, ['personal', 'docentes', 'profesores', 'staff'])) {
            $resolved[] = 'alerts_personal';
        } elseif (in_array($t, ['familias', 'familia', 'familiar', 'tutores', 'tutor'])) {
            $resolved[] = 'alerts_familiar';
        } elseif (in_array($t, ['todos', 'all'])) {
            $resolved[] = 'todos';
        } elseif (!empty($t)) {
            $resolved[] = (strpos($t, 'alerts_') === 0) ? $t : 'alerts_' . $t;
        }
    }
    return array_values(array_unique($resolved));
}

/**
 * Envía notificaciones heartbeat FCM de mantenimiento 24/7 desde la Nube.
 * Se invoca vía Cron Job en cPanel cuando el servidor local escolar está apagado en vacaciones.
 */
function cron_heartbeat_cloud() {
    try {
        $service_account_file = get_firebase_service_account_path();
        if ($service_account_file === null) {
            json_response(['error' => 'Configuración FCM faltante'], 500);
        }

        $access_token = get_fcm_access_token($service_account_file);
        $json_data = json_decode(file_get_contents($service_account_file), true);
        $project_id = is_array($json_data) ? ($json_data['project_id'] ?? null) : null;

        if (!$access_token || !$project_id) {
            json_response(['error' => 'Error de autenticación FCM Nube'], 500);
        }

        $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";
        $topics = ['alerts_estudiante', 'alerts_personal', 'alerts_familiar'];
        $sent_count = 0;

        foreach ($topics as $topic) {
            $fcm_payload = [
                'message' => [
                    'topic' => $topic,
                    'data' => [
                        'category' => 'HEARTBEAT',
                        'title' => 'Heartbeat',
                        'body' => 'Keep-alive Nube',
                        'sender_name' => 'Sistema Nube',
                        'sender_role' => 'Mantenimiento 24/7',
                        'priority' => 'high'
                    ],
                    'android' => [
                        'priority' => 'high',
                        'ttl' => '86400s'
                    ]
                ]
            ];

            $ch = curl_init($url);
            curl_setopt($ch, CURLOPT_POST, true);
            curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($fcm_payload));
            curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
            curl_setopt($ch, CURLOPT_HTTPHEADER, [
                'Authorization: Bearer ' . $access_token,
                'Content-Type: application/json'
            ]);
            $response = curl_exec($ch);
            $http_code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
            curl_close($ch);

            if ($http_code === 200) {
                $sent_count++;
            } else {
                log_api("Fallo al enviar Heartbeat Nube a $topic (HTTP $http_code): $response", 'WARNING');
            }
        }

        log_api("Heartbeat Nube ejecutado exitosamente: $sent_count/" . count($topics) . " canales notificados.");
        json_response([
            'status' => 'success',
            'message' => "Heartbeat Nube FCM enviado exitosamente ($sent_count/" . count($topics) . " tópicos)",
            'timestamp' => date('Y-m-d H:i:s')
        ], 200);

    } catch (Exception $e) {
        log_api("Error en cron_heartbeat_cloud: " . $e->getMessage(), 'ERROR');
        json_response(['error' => $e->getMessage()], 500);
    }
}

/**
 * Envía un mensaje FCM HTTP v1 directo a un dispositivo usando su token FCM.
 */
function send_fcm_v1_message($fcm_token, $title, $body, $data_payload = [], $key_file = null) {
    if (!$key_file) {
        $key_file = get_firebase_service_account_path();
    }
    if (!is_string($key_file) || !is_readable($key_file) || empty($fcm_token) || $fcm_token === 'PENDING_TOKEN') {
        return false;
    }

    $access_token = get_fcm_access_token($key_file);
    if (!$access_token) {
        log_api("send_fcm_v1_message: No se pudo obtener access_token FCM", 'WARNING');
        return false;
    }

    $key_data = json_decode(file_get_contents($key_file), true);
    $project_id = is_array($key_data) ? ($key_data['project_id'] ?? null) : null;
    if (!$project_id) {
        log_api("send_fcm_v1_message: project_id no encontrado en la credencial de Firebase", 'WARNING');
        return false;
    }

    $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

    $string_data = [];
    if (is_array($data_payload)) {
        foreach ($data_payload as $k => $v) {
            $string_data[(string)$k] = is_bool($v) ? ($v ? 'true' : 'false') : (string)$v;
        }
    }

    $payload = [
        'message' => [
            'token' => $fcm_token,
            'notification' => [
                'title' => $title,
                'body' => $body,
            ],
            'data' => $string_data,
            'android' => [
                'priority' => 'high',
                'notification' => [
                    'sound' => 'default',
                    'channel_id' => 'emergency_channel'
                ]
            ]
        ]
    ];

    $ch = curl_init();
    curl_setopt($ch, CURLOPT_URL, $url);
    curl_setopt($ch, CURLOPT_POST, true);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_HTTPHEADER, [
        'Authorization: Bearer ' . $access_token,
        'Content-Type: application/json'
    ]);
    curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($payload));
    curl_setopt($ch, CURLOPT_CONNECTTIMEOUT, 5);
    curl_setopt($ch, CURLOPT_TIMEOUT, 15);
    $res_raw = curl_exec($ch);
    $status = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);

    $success = ($status >= 200 && $status < 300);
    if (!$success) {
        log_api("send_fcm_v1_message falló (HTTP $status): $res_raw", 'WARNING');
    }
    return $success;
}

function remote_gatillador_login() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        if (!is_array($input) || empty($input['uid']) || empty($input['password'])) {
            json_response(['error' => 'Credenciales requeridas'], 400);
        }
        $pdo = get_db();
        $stmt = $pdo->prepare("SELECT password_hash, first_name, last_name, role, active, is_gatillador FROM tb_users_status WHERE uid = ?");
        $stmt->execute([$input['uid']]);
        $user = $stmt->fetch();
        if (!$user || empty($user['is_gatillador']) || empty($user['active']) || !verify_pbkdf2_password($input['password'], $user['password_hash'] ?? '')) {
             json_response(['error' => 'Credenciales invalidas'], 401);
        }
        if (!empty($input['device_uuid'])) {
            $stUp = $pdo->prepare("INSERT INTO tb_devices_status (device_uuid, uid, active, is_authorized) VALUES (?, ?, TRUE, TRUE) ON DUPLICATE KEY UPDATE active = TRUE, is_authorized = TRUE");
            $stUp->execute([$input['device_uuid'], $input['uid']]);
        }
        json_response(['status' => 'success', 'token' => 'CLOUD_SESSION_TOKEN', 'is_authorized' => true, 'name' => trim(($user['first_name'] ?? '').' '.($user['last_name'] ?? '')), 'role' => $user['role'] ?? 'Gatillador'], 200);
    } catch (Exception $e) { json_response(['error' => 'Error interno'], 500); }
}

function verify_pbkdf2_password($password, $stored_hash) {
    if (!$stored_hash || strpos($stored_hash, '$') === false) return false;
    list($salt, $hash) = explode('$', $stored_hash);
    return hash_pbkdf2("sha256", $password, $salt, 100000, 64) === $hash;
}

function get_pending_alerts() {
    try {
        $pdo = get_db();
        $stmt = $pdo->query("SELECT message_id, title, body, category, message_type as type, sender_name, sender_role, created_at FROM tb_alerts WHERE processed = FALSE ORDER BY created_at ASC");
        json_response($stmt->fetchAll(), 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function get_alert_by_id() {
    try {
        $message_id = trim($_GET['message_id'] ?? '');
        if (!$message_id) json_response(['error' => 'message_id requerido'], 400);

        $pdo = get_db();
        $stmt = $pdo->prepare("SELECT message_id, title, body, category, message_type as type, sender_name, sender_role, targets, created_at FROM tb_alerts WHERE message_id = ?");
        $stmt->execute([$message_id]);
        $row = $stmt->fetch();
        if ($row) {
            json_response(['status' => 'success', 'alert' => $row], 200);
        } else {
            json_response(['error' => 'Alerta no encontrada'], 404);
        }
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function acknowledge_alerts() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $ids = (is_array($input) && isset($input['message_ids']) && is_array($input['message_ids'])) ? $input['message_ids'] : [];
        if (empty($ids)) json_response(['status' => 'success'], 200);
        $pdo = get_db();
        $placeholders = implode(',', array_fill(0, count($ids), '?'));
        $stmt = $pdo->prepare("UPDATE tb_alerts SET processed = TRUE, processed_at = NOW() WHERE message_id IN ($placeholders)");
        $stmt->execute($ids);
        json_response(['status' => 'success', 'acknowledged' => $stmt->rowCount()], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

// ============================================================================
// GEO-FENCING CLOUD FUNCTIONS (v8.0)
// ============================================================================

function normalize_zone_color_cloud($value, $default = '#2563EB') {
    if (!is_string($value) || trim($value) === '') {
        return $default;
    }
    $candidate = strtoupper(trim($value));
    if (preg_match('/^#[0-9A-F]{6}$/', $candidate)) {
        return $candidate;
    }
    return null;
}

function normalize_zone_description_cloud($value) {
    if ($value === null) return '';
    if (!is_string($value)) return null;
    $trimmed = trim($value);
    if (function_exists('mb_substr')) {
        return mb_substr($trimmed, 0, 200, 'UTF-8');
    }
    return substr($trimmed, 0, 200);
}

function is_valid_geojson_polygon_cloud($geometry) {
    if (!is_array($geometry)) return false;
    $type = $geometry['type'] ?? '';
    $coords = $geometry['coordinates'] ?? null;
    if (!is_array($coords)) return false;
    if ($type === 'Polygon') {
        $polygons = [$coords];
    } elseif ($type === 'MultiPolygon') {
        $polygons = $coords;
    } else {
        return false;
    }
    if (empty($polygons)) return false;
    foreach ($polygons as $rings) {
        if (!is_array($rings) || empty($rings)) return false;
        foreach ($rings as $ring) {
            if (!is_array($ring) || count($ring) < 4) return false;
            $first = $ring[0] ?? null;
            $last = $ring[count($ring) - 1] ?? null;
            if (!is_array($first) || !is_array($last) || count($first) < 2 || count($last) < 2) return false;
            foreach ($ring as $pos) {
                if (!is_array($pos) || count($pos) < 2) return false;
                if (!is_numeric($pos[0]) || !is_numeric($pos[1]) || !is_finite((float)$pos[0]) || !is_finite((float)$pos[1])) return false;
            }
            if ((float)$first[0] !== (float)$last[0] || (float)$first[1] !== (float)$last[1]) return false;
        }
    }
    return true;
}

function serialize_zone_row_cloud($row) {
    $isMaster = !empty($row['is_master_perimeter']);
    $color = !empty($row['color']) ? $row['color'] : ($isMaster ? '#2563EB' : '#16A34A');
    $coords = $row['coordinates'] ?? '[]';
    if (is_string($coords)) {
        $coords = json_decode($coords, true);
    }
    return [
        'id' => intval($row['id'] ?? 0),
        'profile_id' => intval($row['profile_id'] ?? 0),
        'name' => $row['name'] ?? '',
        'description' => $row['description'] ?? '',
        'is_master_perimeter' => $isMaster,
        'is_master' => $isMaster,
        'color' => $color,
        'coordinates' => $coords,
        'created_at' => $row['created_at'] ?? null,
    ];
}

function get_geo_profiles_cloud() {
    try {
        $pdo = get_db();
        $stmt = $pdo->query("
            SELECT p.id, p.name, p.is_active, p.created_at,
                   COUNT(z.id) AS zone_count
            FROM tb_geo_profiles p
            LEFT JOIN tb_school_zones z ON z.profile_id = p.id
            GROUP BY p.id, p.name, p.is_active, p.created_at
            ORDER BY p.id ASC
        ");
        $profiles = [];
        while ($row = $stmt->fetch()) {
            $profiles[] = [
                'id' => intval($row['id']),
                'name' => $row['name'],
                'is_active' => !empty($row['is_active']),
                'zone_count' => intval($row['zone_count'] ?? 0),
                'created_at' => $row['created_at'] ?? null,
            ];
        }
        json_response(['status' => 'success', 'data' => ['profiles' => $profiles]], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function create_geo_profile_cloud() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $name = (is_array($input) && isset($input['name']) && is_string($input['name'])) ? trim($input['name']) : 'Nuevo Mapa';
        if ($name === '' || strlen($name) > 100) {
            json_response(['error' => 'El nombre del perfil debe tener entre 1 y 100 caracteres.'], 400);
        }
        $activate = is_array($input) && !empty($input['activate']);
        $pdo = get_db();
        $stCount = $pdo->query("SELECT COUNT(*) FROM tb_geo_profiles");
        $isFirst = (intval($stCount->fetchColumn()) === 0);
        $isActive = ($isFirst || $activate) ? 1 : 0;

        if ($isActive === 1) {
            $pdo->query("UPDATE tb_geo_profiles SET is_active = 0");
        }
        $stmt = $pdo->prepare("INSERT INTO tb_geo_profiles (name, is_active) VALUES (?, ?)");
        $stmt->execute([$name, $isActive]);
        $newId = intval($pdo->lastInsertId());
        json_response([
            'status' => 'success',
            'id' => $newId,
            'data' => ['id' => $newId, 'name' => $name, 'is_active' => ($isActive === 1), 'zone_count' => 0]
        ], 201);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function update_geo_profile_cloud($profile_id) {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $name = (is_array($input) && isset($input['name']) && is_string($input['name'])) ? trim($input['name']) : '';
        if ($name === '' || strlen($name) > 100) {
            json_response(['error' => 'El nombre del perfil debe tener entre 1 y 100 caracteres.'], 400);
        }
        $pdo = get_db();
        $stCheck = $pdo->prepare("SELECT id, is_active FROM tb_geo_profiles WHERE id = ?");
        $stCheck->execute([$profile_id]);
        $profile = $stCheck->fetch();
        if (!$profile) {
            json_response(['error' => 'Perfil de mapa no encontrado.'], 404);
        }
        $pdo->prepare("UPDATE tb_geo_profiles SET name = ? WHERE id = ?")->execute([$name, $profile_id]);
        json_response(['status' => 'success', 'data' => ['id' => $profile_id, 'name' => $name, 'is_active' => !empty($profile['is_active'])]], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function delete_geo_profile_cloud($profile_id) {
    try {
        $pdo = get_db();
        $stCheck = $pdo->prepare("SELECT id, is_active FROM tb_geo_profiles WHERE id = ?");
        $stCheck->execute([$profile_id]);
        $profile = $stCheck->fetch();
        if (!$profile) {
            json_response(['error' => 'Perfil de mapa no encontrado.'], 404);
        }
        $total = intval($pdo->query("SELECT COUNT(*) FROM tb_geo_profiles")->fetchColumn());
        if ($total <= 1) {
            json_response(['error' => 'No se puede eliminar el único perfil existente.'], 400);
        }
        $pdo->beginTransaction();
        $pdo->prepare("DELETE FROM tb_geo_profiles WHERE id = ?")->execute([$profile_id]);
        $newActiveId = null;
        if (!empty($profile['is_active'])) {
            $nextId = $pdo->query("SELECT id FROM tb_geo_profiles ORDER BY id ASC LIMIT 1")->fetchColumn();
            if ($nextId) {
                $pdo->prepare("UPDATE tb_geo_profiles SET is_active = 1 WHERE id = ?")->execute([$nextId]);
                $newActiveId = intval($nextId);
            }
        }
        $pdo->commit();
        json_response(['status' => 'success', 'data' => ['deleted_id' => $profile_id, 'new_active_id' => $newActiveId]], 200);
    } catch (Exception $e) {
        if (isset($pdo) && $pdo->inTransaction()) $pdo->rollBack();
        json_response(['error' => $e->getMessage()], 500);
    }
}

function activate_geo_profile_cloud($profile_id = null) {
    try {
        if ($profile_id === null) {
            $input = json_decode(file_get_contents('php://input'), true);
            $profile_id = (is_array($input) && isset($input['profile_id'])) ? intval($input['profile_id']) : null;
        }
        if (!$profile_id) json_response(['error' => 'ID requerido'], 400);
        $pdo = get_db();
        $stCheck = $pdo->prepare("SELECT id, name FROM tb_geo_profiles WHERE id = ?");
        $stCheck->execute([$profile_id]);
        $profile = $stCheck->fetch();
        if (!$profile) json_response(['error' => 'Perfil de mapa no encontrado.'], 404);

        $pdo->beginTransaction();
        $pdo->query("UPDATE tb_geo_profiles SET is_active = 0");
        $pdo->prepare("UPDATE tb_geo_profiles SET is_active = 1 WHERE id = ?")->execute([$profile_id]);
        $pdo->commit();
        json_response(['status' => 'success', 'data' => ['id' => intval($profile['id']), 'name' => $profile['name']]], 200);
    } catch (Exception $e) {
        if (isset($pdo) && $pdo->inTransaction()) $pdo->rollBack();
        json_response(['error' => $e->getMessage()], 500);
    }
}

function get_geo_zones_cloud() {
    try {
        $profile_id = isset($_GET['profile_id']) && $_GET['profile_id'] !== '' ? intval($_GET['profile_id']) : null;
        $pdo = get_db();
        $profile = null;
        if ($profile_id) {
            $stP = $pdo->prepare("SELECT id, name FROM tb_geo_profiles WHERE id = ?");
            $stP->execute([$profile_id]);
            $profile = $stP->fetch();
            if (!$profile) {
                json_response(['error' => 'Perfil de mapa no encontrado.'], 404);
            }
            $stmt = $pdo->prepare("SELECT * FROM tb_school_zones WHERE profile_id = ? ORDER BY id ASC");
            $stmt->execute([$profile_id]);
        } else {
            $profile = $pdo->query("SELECT id, name FROM tb_geo_profiles WHERE is_active = 1 LIMIT 1")->fetch();
            if (!$profile) {
                json_response(['status' => 'success', 'data' => ['zones' => [], 'profile_id' => null, 'profile_name' => null]], 200);
            }
            $stmt = $pdo->prepare("SELECT * FROM tb_school_zones WHERE profile_id = ? ORDER BY id ASC");
            $stmt->execute([$profile['id']]);
        }
        $zones = [];
        while($row = $stmt->fetch()) {
            $zones[] = serialize_zone_row_cloud($row);
        }
        json_response([
            'status' => 'success',
            'data' => [
                'zones' => $zones,
                'profile_id' => intval($profile['id']),
                'profile_name' => $profile['name'],
            ]
        ], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function save_geo_zone_cloud() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        if (!is_array($input) || empty($input['name']) || !is_string($input['name'])) {
            json_response(['error' => 'name requerido'], 400);
        }
        $name = trim($input['name']);
        if ($name === '' || strlen($name) > 100) {
            json_response(['error' => 'El nombre debe tener entre 1 y 100 caracteres.'], 400);
        }
        $description = normalize_zone_description_cloud($input['description'] ?? '');
        if ($description === null) json_response(['error' => 'Descripción inválida.'], 400);
        $isMaster = !empty($input['is_master']) || !empty($input['is_master_perimeter']);
        $color = normalize_zone_color_cloud($input['color'] ?? null, $isMaster ? '#2563EB' : '#16A34A');
        if ($color === null) json_response(['error' => 'Color inválido. Use formato #RRGGBB.'], 400);
        $coords = $input['coordinates'] ?? null;
        if (!is_valid_geojson_polygon_cloud($coords)) {
            json_response(['error' => 'Geometría GeoJSON inválida.'], 400);
        }

        $pdo = get_db();
        $profile_id = !empty($input['profile_id']) ? intval($input['profile_id']) : null;
        if ($profile_id) {
            $stP = $pdo->prepare("SELECT id FROM tb_geo_profiles WHERE id = ?");
            $stP->execute([$profile_id]);
            if (!$stP->fetchColumn()) json_response(['error' => 'Perfil destino no existe.'], 404);
        } else {
            $profile_id = $pdo->query("SELECT id FROM tb_geo_profiles WHERE is_active = 1 LIMIT 1")->fetchColumn();
            if (!$profile_id) json_response(['error' => 'Cree un perfil primero.'], 400);
            $profile_id = intval($profile_id);
        }

        $stmt = $pdo->prepare("INSERT INTO tb_school_zones (profile_id, name, description, is_master_perimeter, color, coordinates) VALUES (?, ?, ?, ?, ?, ?)");
        $stmt->execute([$profile_id, $name, $description, $isMaster ? 1 : 0, $color, json_encode($coords)]);
        $newId = intval($pdo->lastInsertId());
        $stRow = $pdo->prepare("SELECT * FROM tb_school_zones WHERE id = ?");
        $stRow->execute([$newId]);
        $created = $stRow->fetch();
        json_response(['status' => 'success', 'id' => $newId, 'data' => serialize_zone_row_cloud($created)], 201);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function update_geo_zone_cloud($zone_id = null) {
    try {
        if ($zone_id === null) {
            $zone_id = isset($_GET['id']) ? intval($_GET['id']) : null;
        }
        if (!$zone_id) json_response(['error' => 'ID requerido'], 400);
        $input = json_decode(file_get_contents('php://input'), true);
        if (!is_array($input)) json_response(['error' => 'JSON inválido'], 400);

        $pdo = get_db();
        $stCheck = $pdo->prepare("SELECT * FROM tb_school_zones WHERE id = ?");
        $stCheck->execute([$zone_id]);
        $existing = $stCheck->fetch();
        if (!$existing) json_response(['error' => 'Zona no encontrada'], 404);

        $sets = [];
        $params = [];

        if (array_key_exists('name', $input)) {
            if (!is_string($input['name'])) json_response(['error' => 'Nombre inválido'], 400);
            $name = trim($input['name']);
            if ($name === '' || strlen($name) > 100) json_response(['error' => 'El nombre debe tener entre 1 y 100 caracteres.'], 400);
            $sets[] = 'name = ?';
            $params[] = $name;
        }
        if (array_key_exists('description', $input)) {
            $description = normalize_zone_description_cloud($input['description']);
            if ($description === null) json_response(['error' => 'Descripción inválida.'], 400);
            $sets[] = 'description = ?';
            $params[] = $description;
        }
        if (array_key_exists('is_master', $input) || array_key_exists('is_master_perimeter', $input)) {
            $rawMaster = array_key_exists('is_master', $input) ? $input['is_master'] : $input['is_master_perimeter'];
            $sets[] = 'is_master_perimeter = ?';
            $params[] = !empty($rawMaster) ? 1 : 0;
        }
        if (array_key_exists('color', $input)) {
            $color = normalize_zone_color_cloud($input['color'], null);
            if ($color === null) json_response(['error' => 'Color inválido. Use formato #RRGGBB.'], 400);
            $sets[] = 'color = ?';
            $params[] = $color;
        }
        if (array_key_exists('coordinates', $input)) {
            if (!is_valid_geojson_polygon_cloud($input['coordinates'])) {
                json_response(['error' => 'Geometría GeoJSON inválida.'], 400);
            }
            $sets[] = 'coordinates = ?';
            $params[] = json_encode($input['coordinates']);
        }

        if (empty($sets)) json_response(['error' => 'No se enviaron campos para actualizar.'], 400);
        $params[] = $zone_id;
        $pdo->prepare("UPDATE tb_school_zones SET " . implode(', ', $sets) . " WHERE id = ?")->execute($params);

        $stRow = $pdo->prepare("SELECT * FROM tb_school_zones WHERE id = ?");
        $stRow->execute([$zone_id]);
        $updated = $stRow->fetch();
        json_response(['status' => 'success', 'data' => serialize_zone_row_cloud($updated)], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function delete_geo_zone_cloud($zone_id = null) {
    try {
        if ($zone_id === null) {
            $zone_id = isset($_GET['id']) ? intval($_GET['id']) : null;
        }
        if (!$zone_id) json_response(['error' => 'ID requerido'], 400);
        $pdo = get_db();
        $st = $pdo->prepare("DELETE FROM tb_school_zones WHERE id = ?");
        $st->execute([$zone_id]);
        if ($st->rowCount() === 0) json_response(['error' => 'Zona no encontrada'], 404);
        json_response(['status' => 'success', 'data' => ['id' => $zone_id]], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function export_geo_profile_cloud($profile_id) {
    try {
        $pdo = get_db();
        $stP = $pdo->prepare("SELECT id, name FROM tb_geo_profiles WHERE id = ?");
        $stP->execute([$profile_id]);
        $profile = $stP->fetch();
        if (!$profile) json_response(['error' => 'Perfil de mapa no encontrado.'], 404);

        $stmt = $pdo->prepare("SELECT name, description, is_master_perimeter as is_master, color, coordinates FROM tb_school_zones WHERE profile_id = ? ORDER BY id ASC");
        $stmt->execute([$profile_id]);
        $zones = [];
        while($row = $stmt->fetch()) {
            $isMaster = !empty($row['is_master']);
            $zones[] = [
                'name' => $row['name'],
                'description' => $row['description'] ?? '',
                'is_master' => $isMaster,
                'color' => !empty($row['color']) ? $row['color'] : ($isMaster ? '#2563EB' : '#16A34A'),
                'coordinates' => json_decode($row['coordinates'] ?? '[]', true),
            ];
        }
        json_response([
            'status' => 'success',
            'data' => [
                'format' => 'angel-guardian-map',
                'version' => 1,
                'profile' => ['name' => $profile['name']],
                'zones' => $zones,
            ]
        ], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function import_geo_profile_cloud() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        if (!is_array($input) || ($input['format'] ?? '') !== 'angel-guardian-map' || intval($input['version'] ?? 0) !== 1) {
            json_response(['error' => 'Archivo de mapa Ángel Guardián incompatible.'], 400);
        }
        $input['mode'] = 'new_profile';
        $input['allow_empty'] = true;
        import_geo_config_cloud($input);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function export_geo_config_cloud() {
    try {
        $profile_id = isset($_GET['profile_id']) && $_GET['profile_id'] !== '' ? intval($_GET['profile_id']) : null;
        $pdo = get_db();
        if ($profile_id) {
            $stP = $pdo->prepare("SELECT id, name FROM tb_geo_profiles WHERE id = ?");
            $stP->execute([$profile_id]);
            $profile = $stP->fetch();
            if (!$profile) json_response(['error' => 'Perfil de mapa no encontrado.'], 404);
        } else {
            $profile = $pdo->query("SELECT id, name FROM tb_geo_profiles WHERE is_active = 1 LIMIT 1")->fetch();
        }
        if (!$profile) {
            json_response(['status' => 'success', 'data' => ['profile' => null, 'zones' => []]], 200);
        }

        $stmt = $pdo->prepare("SELECT name, description, is_master_perimeter as is_master, color, coordinates FROM tb_school_zones WHERE profile_id = ? ORDER BY id ASC");
        $stmt->execute([$profile['id']]);
        $zones = [];
        while($row = $stmt->fetch()) {
            $isMaster = !empty($row['is_master']);
            $zones[] = [
                'name' => $row['name'],
                'description' => $row['description'] ?? '',
                'is_master' => $isMaster,
                'color' => !empty($row['color']) ? $row['color'] : ($isMaster ? '#2563EB' : '#16A34A'),
                'coordinates' => json_decode($row['coordinates'] ?? '[]', true),
            ];
        }
        json_response([
            'status' => 'success',
            'data' => [
                'profile' => ['id' => intval($profile['id']), 'name' => $profile['name']],
                'zones' => $zones,
            ]
        ], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function import_geo_config_cloud($overrideInput = null) {
    try {
        $input = is_array($overrideInput) ? $overrideInput : json_decode(file_get_contents('php://input'), true);
        if (!is_array($input)) json_response(['error' => 'JSON inválido'], 400);
        $zones = (isset($input['zones']) && is_array($input['zones'])) ? $input['zones'] : [];
        $allowEmpty = !empty($input['allow_empty']);
        if (empty($zones) && !$allowEmpty) {
            json_response(['error' => 'La lista de zonas está vacía. Se canceló para evitar borrar el mapa en la nube.'], 400);
        }

        $profileName = '';
        if (!empty($input['profile_name']) && is_string($input['profile_name'])) {
            $profileName = trim($input['profile_name']);
        } elseif (isset($input['profile']['name']) && is_string($input['profile']['name'])) {
            $profileName = trim($input['profile']['name']);
        }
        if (strlen($profileName) > 100) $profileName = substr($profileName, 0, 100);

        $validatedZones = [];
        foreach ($zones as $idx => $z) {
            if (!is_array($z)) continue;
            $name = isset($z['name']) && is_string($z['name']) ? trim($z['name']) : '';
            if ($name === '' || strlen($name) > 100) {
                json_response(['error' => 'Nombre inválido en zona ' . ($idx + 1)], 400);
            }
            $isMaster = !empty($z['is_master']) || !empty($z['is_master_perimeter']);
            $color = normalize_zone_color_cloud($z['color'] ?? null, $isMaster ? '#2563EB' : '#16A34A');
            if ($color === null) {
                json_response(['error' => 'Color inválido en zona ' . ($idx + 1)], 400);
            }
            $desc = normalize_zone_description_cloud($z['description'] ?? '');
            if ($desc === null) {
                json_response(['error' => 'Descripción inválida en zona ' . ($idx + 1)], 400);
            }
            $coords = $z['coordinates'] ?? null;
            if (!is_valid_geojson_polygon_cloud($coords)) {
                json_response(['error' => 'Geometría inválida en zona ' . ($idx + 1)], 400);
            }
            $validatedZones[] = [
                'name' => $name,
                'description' => $desc,
                'is_master' => $isMaster ? 1 : 0,
                'color' => $color,
                'coordinates' => $coords,
            ];
        }

        $mode = $input['mode'] ?? 'replace';
        $pdo = get_db();
        $pdo->beginTransaction();

        if ($mode === 'new_profile') {
            $pdo->query("UPDATE tb_geo_profiles SET is_active = 0");
            $newName = $profileName !== '' ? $profileName : 'Mapa Importado';
            $stNew = $pdo->prepare("INSERT INTO tb_geo_profiles (name, is_active) VALUES (?, 1)");
            $stNew->execute([$newName]);
            $profile_id = intval($pdo->lastInsertId());
            $finalName = $newName;
        } else {
            $stP = $pdo->query("SELECT id, name FROM tb_geo_profiles WHERE is_active = 1 LIMIT 1");
            $activeProfile = $stP->fetch();
            if (!$activeProfile) {
                $newName = $profileName !== '' ? $profileName : 'Mapa Importado';
                $stNew = $pdo->prepare("INSERT INTO tb_geo_profiles (name, is_active) VALUES (?, 1)");
                $stNew->execute([$newName]);
                $profile_id = intval($pdo->lastInsertId());
                $finalName = $newName;
            } else {
                $profile_id = intval($activeProfile['id']);
                $finalName = $activeProfile['name'];
                if ($profileName !== '') {
                    $pdo->prepare("UPDATE tb_geo_profiles SET name = ? WHERE id = ?")->execute([$profileName, $profile_id]);
                    $finalName = $profileName;
                }
            }
            $pdo->prepare("DELETE FROM tb_school_zones WHERE profile_id = ?")->execute([$profile_id]);
        }

        $stmt = $pdo->prepare("INSERT INTO tb_school_zones (profile_id, name, description, is_master_perimeter, color, coordinates) VALUES (?, ?, ?, ?, ?, ?)");
        foreach ($validatedZones as $vz) {
            $stmt->execute([
                $profile_id,
                $vz['name'],
                $vz['description'],
                $vz['is_master'],
                $vz['color'],
                json_encode($vz['coordinates']),
            ]);
        }

        $pdo->commit();
        json_response([
            'status' => 'success',
            'data' => ['id' => $profile_id, 'profile_id' => $profile_id, 'name' => $finalName, 'zones' => count($validatedZones)]
        ], 200);
    } catch (Exception $e) {
        if (isset($pdo) && $pdo->inTransaction()) $pdo->rollBack();
        json_response(['error' => $e->getMessage()], 500);
    }
}

function purge_old_records() {
    try {
        $default_retention = defined('DEFAULT_RETENTION_DAYS') ? DEFAULT_RETENTION_DAYS : 180;
        $days = isset($_GET['days']) ? intval($_GET['days']) : $default_retention;
        if ($days < 1) $days = $default_retention;
        $pdo = get_db();

        $st1 = $pdo->prepare("DELETE FROM tb_activations WHERE received_at < DATE_SUB(NOW(), INTERVAL ? DAY)");
        $st1->execute([$days]);
        $deleted_act = $st1->rowCount();

        $st2 = $pdo->prepare("DELETE FROM tb_confirmations WHERE received_at < DATE_SUB(NOW(), INTERVAL ? DAY) OR timestamp < DATE_SUB(NOW(), INTERVAL ? DAY)");
        $st2->execute([$days, $days]);
        $deleted_conf = $st2->rowCount();

        $st3 = $pdo->prepare("DELETE FROM tb_alerts WHERE processed = TRUE AND created_at < DATE_SUB(NOW(), INTERVAL ? DAY)");
        $st3->execute([$days]);
        $deleted_alerts = $st3->rowCount();

        log_api("Mantenimiento: Purga de registros > $days dias realizada (Act: $deleted_act, Conf: $deleted_conf, Alert: $deleted_alerts)", 'INFO');

        json_response([
            'status' => 'success',
            'message' => "Purga de mantenimiento completada (registros > $days días)",
            'data' => [
                'deleted_activations' => $deleted_act,
                'deleted_confirmations' => $deleted_conf,
                'deleted_alerts' => $deleted_alerts
            ]
        ], 200);
    } catch (Exception $e) {
        log_api("Error en purga de mantenimiento: " . $e->getMessage(), 'ERROR');
        json_response(['error' => $e->getMessage()], 500);
    }
}

function get_global_status_cloud() {
    try {
        $pdo = get_db();
        $date = $_GET['date'] ?? date('Y-m-d');

        $sql = "
            SELECT u.uid, u.role, u.first_name, u.last_name, u.initial_grade, u.is_gatillador,
                   c.status as status_code, c.location, c.sector, c.estudiantes_cargo, c.battery,
                   c.timestamp as read_at
            FROM tb_users_status u
            INNER JOIN (
                SELECT c1.*
                FROM tb_confirmations c1
                INNER JOIN (
                    SELECT uid, MAX(received_at) as max_time
                    FROM tb_confirmations
                    WHERE (DATE(timestamp) = :req_date OR DATE(received_at) = :req_date)
                      AND id_alerta NOT LIKE 'ACT-%'
                      AND id_alerta NOT LIKE 'ROLE_%'
                      AND id_alerta NOT LIKE 'HEARTBEAT%'
                    GROUP BY uid
                ) c2 ON c1.uid = c2.uid AND c1.received_at = c2.max_time
            ) c ON u.uid = c.uid
            WHERE u.active = 1
        ";

        $stmt = $pdo->prepare($sql);
        $stmt->execute(['req_date' => $date]);

        $users = [];
        while($row = $stmt->fetch()) {
            $name = trim(($row['first_name'] ?? '') . ' ' . ($row['last_name'] ?? ''));
            if (empty($name)) { $name = $row['uid']; }

            $users[] = [
                'uid' => $row['uid'],
                'name' => $name,
                'role' => $row['role'] ?? 'estudiante',
                'grade' => $row['initial_grade'] ?? '',
                'initial_grade' => $row['initial_grade'] ?? '',
                'is_gatillador' => (bool)($row['is_gatillador'] ?? false),
                'status_code' => intval($row['status_code'] ?? 1),
                'read_at' => $row['read_at'] ?? date('Y-m-d H:i:s'),
                'battery' => isset($row['battery']) && $row['battery'] !== null ? intval($row['battery']) : null,
                'location' => $row['location'] ?? null,
                'sector' => $row['sector'] ?? null,
                'estudiantes_cargo' => isset($row['estudiantes_cargo']) ? intval($row['estudiantes_cargo']) : 0,
                'location_display' => $row['sector'] ?? 'N/A'
            ];
        }

        if (empty($users)) {
            $stmtFallback = $pdo->prepare("SELECT uid, role, first_name, last_name, initial_grade, is_gatillador, updated_at FROM tb_users_status WHERE active = 1");
            $stmtFallback->execute();
            while($row = $stmtFallback->fetch()) {
                $name = trim(($row['first_name'] ?? '') . ' ' . ($row['last_name'] ?? ''));
                if (empty($name)) { $name = $row['uid']; }
                $users[] = [
                    'uid' => $row['uid'],
                    'name' => $name,
                    'role' => $row['role'] ?? 'estudiante',
                    'grade' => $row['initial_grade'] ?? '',
                    'initial_grade' => $row['initial_grade'] ?? '',
                    'is_gatillador' => (bool)($row['is_gatillador'] ?? false),
                    'status_code' => 1,
                    'read_at' => $row['updated_at'] ?? date('Y-m-d H:i:s'),
                    'battery' => null,
                    'location' => null,
                    'sector' => null,
                    'estudiantes_cargo' => 0,
                    'location_display' => 'N/A'
                ];
            }
        }

        $stmtCrisis = $pdo->prepare("SELECT COUNT(*) as active FROM tb_alerts WHERE DATE(created_at) = :req_date AND (category = 'EMERGENCY' OR category = 'SIMULACRO')");
        $stmtCrisis->execute(['req_date' => $date]);
        $crisisActive = ($stmtCrisis->fetch()['active'] ?? 0) > 0;

        json_response([
            'status' => 'success',
            'data' => [
                'users' => $users,
                'crisis_active' => $crisisActive
            ]
        ], 200);
    } catch (Exception $e) {
        log_api("Error en global status cloud: " . $e->getMessage(), 'ERROR');
        json_response(['error' => $e->getMessage()], 500);
    }
}

function get_today_readings_cloud() {
    try {
        $pdo = get_db();
        $date = $_GET['date'] ?? date('Y-m-d');

        $stmt = $pdo->prepare("SELECT message_id, title, body, category, targets, sender_name, sender_role, created_at as sent_at FROM tb_alerts WHERE DATE(created_at) = ? AND category NOT IN ('SYSTEM', 'SISTEMA', 'HEARTBEAT') AND message_id NOT LIKE 'ACT-%' AND message_id NOT LIKE 'ROLE_%' ORDER BY created_at DESC");
        $stmt->execute([$date]);
        $alerts = [];
        while($row = $stmt->fetch()) {
            $row['is_active'] = true;
            $raw_t = $row['targets'] ?? '[]';
            $targets_parsed = [];
            if (is_string($raw_t)) {
                $decoded = json_decode($raw_t, true);
                if (is_array($decoded)) {
                    $targets_parsed = $decoded;
                } else {
                    $clean = trim($raw_t, "[]'\"");
                    $targets_parsed = array_filter(array_map('trim', explode(',', $clean)));
                }
            } elseif (is_array($raw_t)) {
                $targets_parsed = $raw_t;
            }

            if (empty($targets_parsed)) {
                $text_search = strtolower(($row['title'] ?? '') . ' ' . ($row['body'] ?? ''));
                if (strpos($text_search, 'estudiante') !== false || strpos($text_search, 'alumno') !== false || strpos($text_search, 'est.') !== false) {
                    $targets_parsed[] = 'estudiante';
                }
                if (strpos($text_search, 'personal') !== false || strpos($text_search, 'docente') !== false || strpos($text_search, 'maestro') !== false || strpos($text_search, 'preceptor') !== false) {
                    $targets_parsed[] = 'personal';
                }
                if (strpos($text_search, 'famili') !== false || strpos($text_search, 'tutor') !== false || strpos($text_search, 'padre') !== false) {
                    $targets_parsed[] = 'familia';
                }
            }

            $row['targets'] = $targets_parsed;

            $stmtConf = $pdo->prepare("
                SELECT u.uid, u.role, u.first_name, u.last_name, u.initial_grade, u.is_gatillador,
                       c.status as status_code, c.location, c.sector, c.estudiantes_cargo, c.battery,
                       c.timestamp as read_at
                FROM tb_confirmations c
                INNER JOIN tb_users_status u ON c.uid = u.uid
                INNER JOIN (
                    SELECT uid, MAX(received_at) as max_time
                    FROM tb_confirmations
                    WHERE id_alerta = ?
                    GROUP BY uid
                ) c2 ON c.uid = c2.uid AND c.received_at = c2.max_time
            ");
            $stmtConf->execute([$row['message_id']]);
            $users = [];
            while($uRow = $stmtConf->fetch()) {
                $name = trim(($uRow['first_name'] ?? '') . ' ' . ($uRow['last_name'] ?? ''));
                if (empty($name)) { $name = $uRow['uid']; }
                $users[] = [
                    'uid' => $uRow['uid'],
                    'name' => $name,
                    'role' => $uRow['role'] ?? 'estudiante',
                    'grade' => $uRow['initial_grade'] ?? '',
                    'initial_grade' => $uRow['initial_grade'] ?? '',
                    'is_gatillador' => (bool)($uRow['is_gatillador'] ?? false),
                    'status_code' => intval($uRow['status_code'] ?? 1),
                    'read_at' => $uRow['read_at'] ?? date('Y-m-d H:i:s'),
                    'battery' => isset($uRow['battery']) && $uRow['battery'] !== null ? intval($uRow['battery']) : null,
                    'location' => $uRow['location'] ?? null,
                    'sector' => $uRow['sector'] ?? null,
                    'estudiantes_cargo' => isset($uRow['estudiantes_cargo']) ? intval($uRow['estudiantes_cargo']) : 0,
                    'location_display' => $uRow['sector'] ?? 'N/A'
                ];
            }
            $row['users'] = $users;
            $alerts[] = $row;
        }

        json_response([
            'status' => 'success',
            'data' => [
                'alerts' => $alerts
            ]
        ], 200);
    } catch (Exception $e) {
        log_api("Error en today readings cloud: " . $e->getMessage(), 'ERROR');
        json_response(['error' => $e->getMessage()], 500);
    }
}

function get_map_keys_config_cloud() {
    $carto_key = (defined('CARTO_MAP_KEY') && CARTO_MAP_KEY !== '') ? CARTO_MAP_KEY : '';
    json_response([
        'status' => 'success',
        'message' => 'Configuración de mapa obtenida desde Nube',
        'data' => [
            'carto_api_key' => $carto_key
        ]
    ], 200);
}
?>
