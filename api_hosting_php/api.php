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
header('Access-Control-Allow-Methods: GET, POST, OPTIONS, DELETE');
header('Access-Control-Allow-Headers: Content-Type, X-API-Key');
header('Content-Type: application/json; charset=utf-8');

if ($_SERVER['REQUEST_METHOD'] === 'OPTIONS') { exit; }

verify_api_key();

$method = $_SERVER['REQUEST_METHOD'];
$request_uri = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
$path = rtrim($request_uri, '/');

log_api("$method $path");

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
// --- NUEVOS ENDPOINTS DE MAPA HÍBRIDO v7.6 ---
elseif ($method === 'GET' && match_route('geo/profiles', $path)) {
    get_geo_profiles_cloud();
}
elseif ($method === 'POST' && match_route('geo/profiles', $path)) {
    create_geo_profile_cloud();
}
elseif ($method === 'POST' && match_route('geo/profiles/activate', $path)) {
    // Para simplificar ruteo, pasamos ID por body o parametro
    activate_geo_profile_cloud();
}
elseif ($method === 'GET' && match_route('geo/zones', $path)) {
    get_geo_zones_cloud();
}
elseif ($method === 'POST' && match_route('geo/zones', $path)) {
    save_geo_zone_cloud();
}
elseif ($method === 'DELETE' && match_route('geo/zones', $path)) {
    delete_geo_zone_cloud();
}
elseif ($method === 'POST' && match_route('geo/import', $path)) {
    import_geo_config_cloud();
}
elseif ($method === 'GET' && match_route('geo/export', $path)) {
    export_geo_config_cloud();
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
        $ids = $input['confirmation_ids'] ?? [];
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
        $payload = $input['payload'] ?? null;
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
            $payload['uid'],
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

        $active = (bool)$row['active'];
        $fcm_state = strtolower(trim((string)$row['fcm_state']));
        $is_gatillador = (bool)($row['is_gatillador'] ?? false);

        $activated = $device_uuid ? false : $active;
        $is_authorized = $is_gatillador && $active;

        if ($device_uuid) {
            $stDev = $pdo->prepare("SELECT active, is_authorized FROM tb_devices_status WHERE device_uuid = ? AND uid = ?");
            $stDev->execute([$device_uuid, $uid]);
            $devRow = $stDev->fetch();

            if ($devRow) {
                $activated = (bool)$devRow['active'];
                $is_authorized = (bool)$devRow['is_authorized'] && (bool)$devRow['active'] && $is_gatillador && $active;
            } else {
                $activated = false;
                $is_authorized = false;
            }
        }

        json_response(['status' => 'success', 'data' => [
            'uid' => $row['uid'],
            'active' => $active,
            'role' => $row['role'],
            'rank' => $row['rank'] ?? null,
            'first_name' => $row['first_name'],
            'last_name' => $row['last_name'],
            'initial_grade' => $row['initial_grade'],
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
        // Obtenemos el mensaje más reciente que sea o crítico o un cierre
        $stmt = $pdo->query("SELECT category, message_type FROM tb_alerts
                            WHERE created_at >= CURDATE()
                            AND (category IN ('EMERGENCY', 'SIMULACRO') OR message_type = 'ALL_CLEAR')
                            ORDER BY created_at DESC LIMIT 1");
        $latest = $stmt->fetch();

        if (!$latest) return false;

        // Si lo último fue una alerta crítica, la crisis sigue activa
        return in_array($latest['category'], ['EMERGENCY', 'SIMULACRO']);
    } catch (Exception $e) { return false; }
}

function upsert_device_status() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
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
            $input['active'] ? 1 : 0,
            $input['is_authorized'] ? 1 : 0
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
        $uid = $input['uid'];
        $pdo = get_db();
        $is_gat = isset($input['is_gatillador']) ? (bool)$input['is_gatillador'] : false;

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
            $input['role'],
            $input['rank'] ?? null,
            $input['first_name'] ?? null,
            $input['last_name'] ?? null,
            $input['initial_grade'] ?? null,
            $input['device_id'] ?? null,
            $input['device_name'] ?? null,
            $input['active'] ? 1 : 0,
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
        $users = $input['users'] ?? [];
        if (empty($users)) {
            json_response(['status' => 'success', 'updated' => 0], 200);
        }

        $pdo = get_db();
        $stmt_usr = $pdo->prepare("INSERT INTO tb_users_status (uid, role, rank, first_name, last_name, initial_grade, active, fcm_state, is_gatillador, password_hash, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NOW()) ON DUPLICATE KEY UPDATE role = VALUES(role), rank = VALUES(rank), first_name = VALUES(first_name), last_name = VALUES(last_name), initial_grade = VALUES(initial_grade), active = VALUES(active), fcm_state = VALUES(fcm_state), is_gatillador = VALUES(is_gatillador), password_hash = IFNULL(VALUES(password_hash), password_hash), updated_at = NOW()");

        $updated_count = 0;
        foreach ($users as $u) {
            if (empty($u['uid'])) continue;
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
        $alert = $input['alert'] ?? null;
        if (!$alert || !isset($alert['message_id'])) {
            json_response(['error' => 'Payload de alerta invalido'], 400);
        }
        $targets = isset($input['targets']) ? json_encode($input['targets']) : null;
        $pdo = get_db();
        $stmt = $pdo->prepare("INSERT INTO tb_alerts (message_id, title, body, category, message_type, sender_name, sender_role, targets, created_at, processed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NOW(), 1) ON DUPLICATE KEY UPDATE title = VALUES(title), body = VALUES(body)");
        $stmt->execute([
            $alert['message_id'],
            $alert['title'] ?? 'Alerta Servidor',
            $alert['body'] ?? $alert['message'] ?? '',
            $alert['category'] ?? 'OPERATIONAL',
            $alert['type'] ?? null,
            $alert['sender_name'] ?? 'Servidor Central',
            $alert['sender_role'] ?? 'Administración',
            $targets
        ]);
        json_response(['status' => 'success', 'message_id' => $alert['message_id']], 201);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function receive_activation_request() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);

        // --- COMPATIBILIDAD v5.9.6 ---
        $uid = $input['uid'] ?? $input['user_id'] ?? null;
        $code = $input['code'] ?? null;
        $uuid = $input['device_uuid'] ?? null;
        $auto_approve = isset($input['auto_approve']) ? (bool)$input['auto_approve'] : true;

        if (!$uid || !$code || !$uuid) {
            $missing = [];
            if (!$uid) $missing[] = 'uid/user_id';
            if (!$code) $missing[] = 'code';
            if (!$uuid) $missing[] = 'device_uuid';
            json_response(['error' => 'Datos incompletos. Faltan: ' . implode(', ', $missing)], 400);
        }

        $pdo = get_db();

        // --- RATE LIMITING PROGRESIVO ANTI-BRUTE-FORCE v8.0.9 ---
        // SOLO incrementa el contador ante INTENTOS FALLIDOS (códigos usados o incorrectos)
        $ip_client = $_SERVER['REMOTE_ADDR'] ?? '0.0.0.0';
        $pdo->exec("CREATE TABLE IF NOT EXISTS tb_activation_rate_limit (
            id INT AUTO_INCREMENT PRIMARY KEY,
            ip VARCHAR(64) NOT NULL,
            attempts INT NOT NULL DEFAULT 0,
            block_level INT NOT NULL DEFAULT 0,
            last_attempt DATETIME NOT NULL,
            block_until DATETIME DEFAULT NULL,
            UNIQUE KEY uk_ip (ip)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");

        // Verificar si la IP está bloqueada activamente por fallos previos
        $stLimit = $pdo->prepare("SELECT attempts, block_level, block_until, TIMESTAMPDIFF(SECOND, NOW(), block_until) as wait_sec FROM tb_activation_rate_limit WHERE ip = ?");
        $stLimit->execute([$ip_client]);
        $limitRow = $stLimit->fetch();

        if ($limitRow && $limitRow['wait_sec'] !== null && $limitRow['wait_sec'] > 0) {
            $wait_sec = (int)$limitRow['wait_sec'];
            json_response(['error' => "Demasiados intentos fallidos de activación. Por seguridad, su IP ha sido pausada temporalmente. Por favor espere {$wait_sec} segundos antes de reintentar."], 429);
        }

        // --- CONTROL MONOUSO: Verificar si el código ya fue consumido anteriormente ---
        $pdo->exec("CREATE TABLE IF NOT EXISTS tb_activations_used (
            id INT AUTO_INCREMENT PRIMARY KEY,
            uid VARCHAR(64) NOT NULL,
            code VARCHAR(64) NOT NULL,
            device_uuid VARCHAR(128) NOT NULL,
            used_at DATETIME NOT NULL,
            UNIQUE KEY uk_uid_code (uid, code)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");

        $stUsed = $pdo->prepare("SELECT id FROM tb_activations_used WHERE uid = ? AND code = ? AND device_uuid != ?");
        $stUsed->execute([$uid, $code, $uuid]);
        if ($stUsed->fetch()) {
            // REGISTRAR INTENTO FALLIDO ANTE CÓDIGO YA USADO / INVÁLIDO (Tolerancia: 10 intentos)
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

        // Si la activación es válida, limpiar bloqueos/fallos acumulados para esta IP
        $pdo->prepare("UPDATE tb_activation_rate_limit SET attempts = 0, block_until = NULL WHERE ip = ?")->execute([$ip_client]);
        $stMark = $pdo->prepare("INSERT INTO tb_activations_used (uid, code, device_uuid, used_at) VALUES (?, ?, ?, NOW()) ON DUPLICATE KEY UPDATE used_at = NOW()");
        $stMark->execute([$uid, $code, $uuid]);

        // Guardar la solicitud con processed = 0 para que la PC local del Servidor la absorba en su radar
        $sql = "INSERT INTO tb_activations (id, uid, code, device_uuid, fcm_token, role, received_at, processed)
                VALUES (?, ?, ?, ?, ?, ?, NOW(), 0)
                ON DUPLICATE KEY UPDATE
                code = VALUES(code),
                fcm_token = VALUES(fcm_token),
                received_at = NOW(),
                processed = 0";

        $stmt = $pdo->prepare($sql);
        $stmt->execute([
            'act_'.uniqid(),
            $uid,
            $code,
            $uuid,
            $input['fcm_token'] ?? '',
            $input['role'] ?? 'estudiante'
        ]);

        // Si auto_approve está activado (por defecto en el QR), registrar inmediatamente el dispositivo en tb_devices_status
        if ($auto_approve) {
            $stDev = $pdo->prepare("INSERT INTO tb_devices_status (device_uuid, uid, device_name, active, is_authorized)
                                    VALUES (?, ?, ?, 1, 1)
                                    ON DUPLICATE KEY UPDATE active = 1, is_authorized = 1");
            $stDev->execute([
                $uuid,
                $uid,
                $input['device_name'] ?? 'Dispositivo Móvil'
            ]);

            // Enviar notificación FCM de Bienvenida y Activación Exitosa desde la Nube
            $fcm_token = $input['fcm_token'] ?? '';
            if (!empty($fcm_token)) {
                try {
                    $stU = $pdo->prepare("SELECT first_name, role FROM tb_users_status WHERE uid = ?");
                    $stU->execute([$uid]);
                    $userRow = $stU->fetch();
                    $first_name = $userRow['first_name'] ?? 'Usuario';
                    $role_disp = ucfirst($userRow['role'] ?? 'estudiante');

                    $service_account_file = __DIR__ . '/firebase/serviceAccountKey.json';
                    if (file_exists($service_account_file)) {
                        $access_token = get_fcm_access_token($service_account_file);
                        $project_id = json_decode(file_get_contents($service_account_file), true)['project_id'];
                        $fcm_url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

                        $fcm_payload = [
                            'message' => [
                                'token' => $fcm_token,
                                'data' => [
                                    'message_id' => 'ACT-WELCOME-' . $uid,
                                    'title' => '¡Sincronización Exitosa!',
                                    'message' => "Bienvenido al sistema institucional, $first_name.",
                                    'category' => 'SYSTEM',
                                    'type' => 'ACTIVATION_SUCCESS',
                                    'user_name' => $first_name,
                                    'user_role' => $role_disp,
                                    'uid' => $uid,
                                    'sent_time' => date('c')
                                ],
                                'android' => ['priority' => 'high']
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
                        curl_exec($ch);
                        curl_close($ch);
                    }
                } catch (Exception $e) {
                    log_api("Error enviando FCM bienvenida nube: " . $e->getMessage(), 'WARNING');
                }
            }
        }

        json_response(['status' => 'success', 'data' => ['auto_approved' => $auto_approve]], 200);
    } catch (Exception $e) {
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
        $ids = $input['activation_ids'] ?? [];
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
        $uid = $input['uid'] ?? null;
        $code = $input['code'] ?? null;

        if (!$uid || !$code) {
            json_response(['error' => 'UID y Código requeridos para revocar.'], 400);
        }

        $pdo = get_db();
        $pdo->exec("CREATE TABLE IF NOT EXISTS tb_activations_used (
            id INT AUTO_INCREMENT PRIMARY KEY,
            uid VARCHAR(64) NOT NULL,
            code VARCHAR(64) NOT NULL,
            device_uuid VARCHAR(128) NOT NULL,
            used_at DATETIME NOT NULL,
            UNIQUE KEY uk_uid_code (uid, code)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");

        $stRev = $pdo->prepare("INSERT INTO tb_activations_used (uid, code, device_uuid, used_at) VALUES (?, ?, 'REVOKED_BY_ADMIN', NOW()) ON DUPLICATE KEY UPDATE device_uuid = 'REVOKED_BY_ADMIN', used_at = NOW()");
        $stRev->execute([$uid, $code]);

        json_response(['status' => 'success', 'message' => "Código $code revocado exitosamente."], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function delete_user_cloud() {
    try {
        $uid = $_GET['uid'] ?? null;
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
        $pdo->exec("CREATE TABLE IF NOT EXISTS tb_cloud_schedules (
            id INT AUTO_INCREMENT PRIMARY KEY,
            title VARCHAR(255) NOT NULL,
            message TEXT NOT NULL,
            category VARCHAR(64) NOT NULL DEFAULT 'OPERATIONAL',
            targets TEXT NOT NULL,
            send_at DATETIME NOT NULL,
            processed TINYINT(1) NOT NULL DEFAULT 0,
            created_at DATETIME NOT NULL,
            processed_at DATETIME DEFAULT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");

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
        $schedule_id = $input['id'] ?? null;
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
        $pdo->exec("CREATE TABLE IF NOT EXISTS tb_cloud_schedules (
            id INT AUTO_INCREMENT PRIMARY KEY,
            title VARCHAR(255) NOT NULL,
            message TEXT NOT NULL,
            category VARCHAR(64) NOT NULL DEFAULT 'OPERATIONAL',
            targets TEXT NOT NULL,
            send_at DATETIME NOT NULL,
            processed TINYINT(1) NOT NULL DEFAULT 0,
            created_at DATETIME NOT NULL,
            processed_at DATETIME DEFAULT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");

        $lock_stmt = $pdo->query("SELECT GET_LOCK('angel_guardian_cloud_schedule_processor', 0)");
        $lock_acquired = (int)$lock_stmt->fetchColumn() === 1;
        if (!$lock_acquired) {
            json_response(['status' => 'busy', 'processed_count' => 0], 200);
        }

        // A previous worker may have died after claiming a row. The named lock
        // guarantees no live processor is still using the processing state.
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

            $targets_arr = json_decode($sched['targets'], true);
            if (!is_array($targets_arr) || !$targets_arr) {
                error_log("Angel Guardian: cloud schedule {$id} has an invalid or empty audience.");
                $release = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 2, processed_at = NOW() WHERE id = ? AND processed = 3");
                $release->execute([$id]);
                $failed_count++;
                continue;
            }
            $allowed_targets = [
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
            foreach ($targets_arr as $target) {
                if (!is_string($target)) {
                    $normalized_targets = [];
                    break;
                }
                $key = strtolower(trim($target));
                if (!isset($allowed_targets[$key])) {
                    $normalized_targets = [];
                    break;
                }
                $normalized_targets[$allowed_targets[$key]] = true;
            }
            if (!$normalized_targets) {
                error_log("Angel Guardian: cloud schedule {$id} has an unsupported audience.");
                $release = $pdo->prepare("UPDATE tb_cloud_schedules SET processed = 2, processed_at = NOW() WHERE id = ? AND processed = 3");
                $release->execute([$id]);
                $failed_count++;
                continue;
            }
            $targets_arr = array_keys($normalized_targets);

            $service_account_file = __DIR__ . '/firebase/serviceAccountKey.json';
            $access_token = get_fcm_access_token($service_account_file);
            $all_targets_sent = (bool)$access_token;
            if (!$access_token) {
                error_log("Angel Guardian: FCM token unavailable for cloud schedule {$id}.");
            } else {
                $fcm_url = 'https://fcm.googleapis.com/v1/projects/angel-guardian-717/messages:send';

                foreach ($targets_arr as $tgt) {
                    $norm_tgt = strtolower(trim((string)$tgt));
                    if ($norm_tgt === 'familia' || $norm_tgt === 'familias' || $norm_tgt === 'familiar') {
                        $topic = "alerts_familiar";
                    } else {
                        $topic = "alerts_" . $norm_tgt;
                    }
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
                            'android' => ['priority' => 'high']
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
        $uid = $input['uid'] ?? null;
        $targets = $input['targets'] ?? [];
        $alert = $input['alert'] ?? null;

        if (!$uid || empty($targets) || !$alert) {
            json_response(['error' => 'UID, targets y alert son requeridos'], 400);
        }

        $pdo = get_db();
        $stmt = $pdo->prepare("SELECT active, is_gatillador, first_name, last_name, role FROM tb_users_status WHERE uid = ?");
        $stmt->execute([$uid]);
        $user = $stmt->fetch();

        if (!$user || !$user['active'] || !$user['is_gatillador']) {
            json_response(['error' => 'No autorizado para disparar alertas'], 403);
        }

        $sender_name = trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? '')) ?: ($alert['sender_name'] ?? 'Gatillador Móvil');
        $sender_role = $user['role'] ?? ($alert['sender_role'] ?? 'Gatillador');

        // Guardar registro de la alerta en tb_alerts para recolección y peritaje en Servidor Python
        $stmt_ins = $pdo->prepare("INSERT INTO tb_alerts (message_id, title, body, category, message_type, sender_name, sender_role, targets, created_at, processed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NOW(), 0) ON DUPLICATE KEY UPDATE title = VALUES(title)");
        $stmt_ins->execute([
            $alert['message_id'],
            $alert['title'],
            $alert['message'] ?? $alert['body'] ?? '',
            $alert['category'] ?? 'EMERGENCY',
            $alert['type'] ?? 'EMERGENCY',
            $sender_name,
            $sender_role,
            json_encode($targets)
        ]);

        $service_account_file = __DIR__ . '/firebase/serviceAccountKey.json';
        if (!file_exists($service_account_file)) {
            json_response(['error' => 'Servidor de nube mal configurado'], 500);
        }

        $access_token = get_fcm_access_token($service_account_file);
        if (!$access_token) {
            json_response(['error' => 'Error de autenticación con Google'], 500);
        }

        $project_id = json_decode(file_get_contents($service_account_file), true)['project_id'];
        $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

        $results = [];
        $resolved_topics = [];
        foreach ($targets as $target) {
            $t = strtolower(trim((string)$target));
            if ($t === 'estudiantes' || $t === 'estudiante' || $t === 'alumnos') {
                $resolved_topics[] = 'alerts_estudiante';
                $resolved_topics[] = 'alerts_estudiantes';
            } elseif ($t === 'personal' || $t === 'docentes' || $t === 'profesores') {
                $resolved_topics[] = 'alerts_personal';
            } elseif ($t === 'familias' || $t === 'familia' || $t === 'familiar' || $t === 'tutores') {
                $resolved_topics[] = 'alerts_familiar';
                $resolved_topics[] = 'alerts_familia';
            } else {
                $resolved_topics[] = "alerts_" . $t;
            }
        }
        $resolved_topics = array_unique($resolved_topics);

        foreach ($resolved_topics as $topic) {
            $payload = [
                'message' => [
                    'topic' => $topic,
                    'data' => [
                        'message_id' => $alert['message_id'],
                        'title' => $alert['title'],
                        'message' => $alert['message'],
                        'category' => $alert['category'] ?? 'EMERGENCY',
                        'sender_name' => $alert['sender_name'] ?? 'Relay Nube',
                        'sender_role' => $alert['sender_role'] ?? 'Gatillador',
                        'sent_time' => date('c'),
                        'source' => 'CLOUD_RELAY'
                    ],
                    'android' => ['priority' => 'high', 'ttl' => '0s']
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
            $results[$target] = ($status === 200);
        }

        json_response(['status' => 'success', 'results' => $results], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function remote_all_clear() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $uid = $input['uid'] ?? null;
        $message_id = $input['message_id'] ?? null;

        if (!$uid || !$message_id) json_response(['error' => 'UID and message_id required'], 400);

        $pdo = get_db();
        // 1. Validar Gatillador
        $st = $pdo->prepare("SELECT active, is_gatillador FROM tb_users_status WHERE uid = ?");
        $st->execute([$uid]);
        $user = $st->fetch();
        if (!$user || !$user['active'] || !$user['is_gatillador']) json_response(['error' => 'No autorizado'], 403);

        // 2. Obtener alerta y audiencia
        $stA = $pdo->prepare("SELECT title, targets FROM tb_alerts WHERE message_id = ?");
        $stA->execute([$message_id]);
        $alert = $stA->fetch();
        if (!$alert) json_response(['error' => 'Alerta no encontrada'], 404);

        $targets = json_decode($alert['targets'] ?? '[]', true) ?: ['estudiantes', 'personal'];

        // 3. Preparar Notificación ALL_CLEAR
        $service_account_file = __DIR__ . '/firebase/serviceAccountKey.json';
        if (!file_exists($service_account_file)) json_response(['error' => 'Configuracion FCM faltante'], 500);

        $access_token = get_fcm_access_token($service_account_file);
        $project_id = json_decode(file_get_contents($service_account_file), true)['project_id'];
        $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

        $is_simulacro = (stripos($alert['title'] ?? '', 'SIMULACRO') !== false);

        if ($is_simulacro) {
            $title = "🟣 SIMULACRO FINALIZADO";
            $body = "El ejercicio de entrenamiento '{$alert['title']}' ha concluido con éxito. Se retoman las actividades normales. Gracias por su participación.";
        } else {
            $title = "✅ PROTOCOLO FINALIZADO - TODO DESPEJADO";
            $body = "La situación de alerta '{$alert['title']}' ha concluido satisfactoriamente. Se retorna a la actividad normal en el establecimiento bajo indicación directiva.";
        }

        $results = [];
        foreach ($targets as $target) {
            $payload = [
                'message' => [
                    'topic' => "alerts_" . strtolower($target),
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
            $results[$target] = ($code === 200);
        }

        json_response(['status' => 'success', 'results' => $results], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function remote_global_all_clear() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $uid = $input['uid'] ?? null;

        if (!$uid) json_response(['error' => 'UID required'], 400);

        $pdo = get_db();
        // 1. Validar Gatillador
        $st = $pdo->prepare("SELECT active, is_gatillador FROM tb_users_status WHERE uid = ?");
        $st->execute([$uid]);
        $user = $st->fetch();
        if (!$user || !$user['active'] || !$user['is_gatillador']) json_response(['error' => 'No autorizado'], 403);

        $targets = ['estudiantes', 'personal', 'familia'];

        // 2. Preparar Notificación GLOBAL
        $service_account_file = __DIR__ . '/firebase/serviceAccountKey.json';
        $access_token = get_fcm_access_token($service_account_file);
        $project_id = json_decode(file_get_contents($service_account_file), true)['project_id'];
        $url = "https://fcm.googleapis.com/v1/projects/$project_id/messages:send";

        $stA = $pdo->query("SELECT title, category FROM tb_alerts WHERE created_at >= CURDATE() AND category IN ('EMERGENCY', 'SIMULACRO') ORDER BY created_at DESC LIMIT 1");
        $latestAlert = $stA->fetch();

        $is_simulacro = $latestAlert && (stripos($latestAlert['title'] ?? '', 'SIMULACRO') !== false || stripos($latestAlert['category'] ?? '', 'SIMULACRO') !== false);

        if ($is_simulacro) {
            $title = "🟣 SIMULACRO FINALIZADO";
            $body = "El ejercicio de entrenamiento ha concluido con éxito. Todas las actividades retoman su curso normal. Gracias por su colaboración.";
        } else {
            $title = "✅ PROTOCOLO FINALIZADO - TODO DESPEJADO";
            $body = "La situación de alerta ha concluido satisfactoriamente. Se retorna a la actividad normal en el establecimiento bajo indicación directiva.";
        }

        $results = [];
        foreach ($targets as $target) {
            $payload = [
                'message' => [
                    'topic' => "alerts_" . strtolower($target),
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
            $results[$target] = ($code === 200);
        }

        json_response(['status' => 'success', 'results' => $results], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function get_fcm_access_token($key_file = null) {
    if (!$key_file) {
        $key_file = __DIR__ . '/firebase/serviceAccountKey.json';
    }
    if (!file_exists($key_file)) return null;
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

function remote_gatillador_login() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $pdo = get_db();
        $stmt = $pdo->prepare("SELECT password_hash, first_name, last_name, role, active, is_gatillador FROM tb_users_status WHERE uid = ?");
        $stmt->execute([$input['uid']]);
        $user = $stmt->fetch();
        if (!$user || !$user['is_gatillador'] || !$user['active'] || !verify_pbkdf2_password($input['password'], $user['password_hash'])) {
             json_response(['error' => 'Credenciales invalidas'], 401);
        }
        if (!empty($input['device_uuid'])) {
            $stUp = $pdo->prepare("INSERT INTO tb_devices_status (device_uuid, uid, active, is_authorized) VALUES (?, ?, TRUE, TRUE) ON DUPLICATE KEY UPDATE active = TRUE, is_authorized = TRUE");
            $stUp->execute([$input['device_uuid'], $input['uid']]);
        }
        json_response(['status' => 'success', 'token' => 'CLOUD_SESSION_TOKEN', 'is_authorized' => true, 'name' => trim($user['first_name'].' '.$user['last_name']), 'role' => $user['role']], 200);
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
        $ids = $input['message_ids'] ?? [];
        if (empty($ids)) json_response(['status' => 'success'], 200);
        $pdo = get_db();
        $placeholders = implode(',', array_fill(0, count($ids), '?'));
        $stmt = $pdo->prepare("UPDATE tb_alerts SET processed = TRUE, processed_at = NOW() WHERE message_id IN ($placeholders)");
        $stmt->execute($ids);
        json_response(['status' => 'success', 'acknowledged' => $stmt->rowCount()], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

// ============================================================================
// GEO-FENCING CLOUD FUNCTIONS (v7.6)
// ============================================================================

function get_geo_profiles_cloud() {
    try {
        $pdo = get_db();
        $stmt = $pdo->query("SELECT * FROM tb_geo_profiles ORDER BY created_at DESC");
        json_response(['status' => 'success', 'data' => ['profiles' => $stmt->fetchAll()]], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function create_geo_profile_cloud() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $name = $input['name'] ?? 'Nuevo Mapa';
        $pdo = get_db();
        // Si es el primero, lo marcamos activo
        $stCount = $pdo->query("SELECT COUNT(*) FROM tb_geo_profiles");
        $isActive = ($stCount->fetchColumn() == 0) ? 1 : 0;

        $stmt = $pdo->prepare("INSERT INTO tb_geo_profiles (name, is_active) VALUES (?, ?)");
        $stmt->execute([$name, $isActive]);
        json_response(['status' => 'success', 'id' => $pdo->lastInsertId()], 201);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function activate_geo_profile_cloud() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $profile_id = $input['profile_id'] ?? null;
        if (!$profile_id) json_response(['error' => 'ID requerido'], 400);
        $pdo = get_db();
        $pdo->query("UPDATE tb_geo_profiles SET is_active = 0");
        $pdo->prepare("UPDATE tb_geo_profiles SET is_active = 1 WHERE id = ?")->execute([$profile_id]);
        json_response(['status' => 'success'], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function get_geo_zones_cloud() {
    try {
        $profile_id = $_GET['profile_id'] ?? null;
        $pdo = get_db();
        if ($profile_id) {
            $stmt = $pdo->prepare("SELECT * FROM tb_school_zones WHERE profile_id = ?");
            $stmt->execute([$profile_id]);
        } else {
            $stmt = $pdo->query("SELECT * FROM tb_school_zones WHERE profile_id = (SELECT id FROM tb_geo_profiles WHERE is_active = 1 LIMIT 1)");
        }
        $zones = [];
        while($row = $stmt->fetch()) {
            $row['is_master_perimeter'] = (bool)$row['is_master_perimeter'];
            $row['coordinates'] = json_decode($row['coordinates'], true);
            $zones[] = $row;
        }
        json_response(['status' => 'success', 'data' => ['zones' => $zones]], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function save_geo_zone_cloud() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $pdo = get_db();
        $stmt = $pdo->prepare("INSERT INTO tb_school_zones (profile_id, name, is_master_perimeter, coordinates) VALUES (?, ?, ?, ?)");
        $stmt->execute([
            $input['profile_id'],
            $input['name'],
            $input['is_master'] ? 1 : 0,
            json_encode($input['coordinates'])
        ]);
        json_response(['status' => 'success', 'id' => $pdo->lastInsertId()], 201);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function delete_geo_zone_cloud() {
    try {
        $zone_id = $_GET['id'] ?? null;
        if (!$zone_id) json_response(['error' => 'ID requerido'], 400);
        $pdo = get_db();
        $pdo->prepare("DELETE FROM tb_school_zones WHERE id = ?")->execute([$zone_id]);
        json_response(['status' => 'success'], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function export_geo_config_cloud() {
    try {
        $pdo = get_db();
        $stmt = $pdo->query("SELECT name, is_master_perimeter as is_master, coordinates FROM tb_school_zones");
        $zones = [];
        while($row = $stmt->fetch()) {
            $row['is_master'] = (bool)$row['is_master'];
            $row['coordinates'] = json_decode($row['coordinates'], true);
            $zones[] = $row;
        }
        json_response(['status' => 'success', 'data' => ['zones' => $zones]], 200);
    } catch (Exception $e) { json_response(['error' => $e->getMessage()], 500); }
}

function import_geo_config_cloud() {
    try {
        $input = json_decode(file_get_contents('php://input'), true);
        $zones = $input['zones'] ?? [];
        $pdo = get_db();

        $pdo->beginTransaction();

        // 1. Obtener o crear perfil por defecto
        $stP = $pdo->query("SELECT id FROM tb_geo_profiles WHERE is_active = 1 LIMIT 1");
        $profile_id = $stP->fetchColumn();
        if (!$profile_id) {
            $pdo->query("INSERT INTO tb_geo_profiles (name, is_active) VALUES ('Mapa Importado', 1)");
            $profile_id = $pdo->lastInsertId();
        }

        // 2. Limpiar zonas actuales del perfil
        $pdo->prepare("DELETE FROM tb_school_zones WHERE profile_id = ?")->execute([$profile_id]);

        // 3. Insertar nuevas
        $stmt = $pdo->prepare("INSERT INTO tb_school_zones (profile_id, name, is_master_perimeter, coordinates) VALUES (?, ?, ?, ?)");
        foreach($zones as $z) {
            $stmt->execute([
                $profile_id,
                $z['name'],
                (isset($z['is_master']) && $z['is_master']) ? 1 : 0,
                json_encode($z['coordinates'])
            ]);
        }

        $pdo->commit();
        json_response(['status' => 'success'], 200);
    } catch (Exception $e) {
        if (isset($pdo)) $pdo->rollBack();
        json_response(['error' => $e->getMessage()], 500);
    }
}

function purge_old_records() {
    try {
        $days = isset($_GET['days']) ? intval($_GET['days']) : 30;
        if ($days < 1) $days = 30;
        $pdo = get_db();

        $st1 = $pdo->prepare("DELETE FROM tb_activations WHERE processed = TRUE AND received_at < DATE_SUB(NOW(), INTERVAL ? DAY)");
        $st1->execute([$days]);
        $deleted_act = $st1->rowCount();

        $st2 = $pdo->prepare("DELETE FROM tb_confirmations WHERE processed = TRUE AND received_at < DATE_SUB(NOW(), INTERVAL ? DAY)");
        $st2->execute([$days]);
        $deleted_conf = $st2->rowCount();

        $st3 = $pdo->prepare("DELETE FROM tb_alerts WHERE synced = TRUE AND created_at < DATE_SUB(NOW(), INTERVAL ? DAY)");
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
?>
