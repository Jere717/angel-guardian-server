-- =============================================================================
-- ESQUEMA OFICIAL DE BASE DE DATOS - ÁNGEL GUARDIÁN V2
-- 
-- Ejecutar en MySQL / MariaDB para la base de datos exclusiva:
-- CREATE DATABASE IF NOT EXISTS escuela7171_angel_guardian CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
-- USE escuela7171_angel_guardian;
-- =============================================================================

-- 1. TABLA: tb_confirmations (Confirmaciones de lectura de alertas)
CREATE TABLE IF NOT EXISTS tb_confirmations (
    id VARCHAR(36) PRIMARY KEY,
    uid VARCHAR(64) NOT NULL,
    id_alerta VARCHAR(40) NOT NULL,
    timestamp DATETIME NOT NULL,
    metodo VARCHAR(20) NOT NULL,
    status INT(1) NULL, -- 1: OK, 2: HELP, 3: INJURED
    location VARCHAR(60) NULL, -- "lat,long"
    sector VARCHAR(30) NULL,
    estudiantes_cargo INT(3) NULL,
    battery INT(3) NULL,
    received_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    processed BOOLEAN DEFAULT FALSE,
    processed_at DATETIME,
    INDEX idx_processed (processed),
    INDEX idx_uid (uid),
    INDEX idx_id_alerta (id_alerta),
    INDEX idx_received_at (received_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 2. TABLA: tb_users_status (Estado de cuentas y permisos)
CREATE TABLE IF NOT EXISTS tb_users_status (
    uid VARCHAR(64) PRIMARY KEY,
    role VARCHAR(20) NOT NULL,
    first_name VARCHAR(80),
    last_name VARCHAR(80),
    initial_grade VARCHAR(3),
    rank VARCHAR(50) NULL,
    active BOOLEAN DEFAULT TRUE,
    fcm_state VARCHAR(12) DEFAULT 'pending',
    is_gatillador BOOLEAN DEFAULT FALSE,
    password_hash VARCHAR(255) NULL,
    device_id INT(11) NULL,
    device_uuid VARCHAR(120) NULL,
    device_name VARCHAR(100) NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_users_role (role),
    INDEX idx_users_active (active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 3. TABLA: tb_devices_status (Registro de dispositivos autorizados)
CREATE TABLE IF NOT EXISTS tb_devices_status (
    device_uuid VARCHAR(120) PRIMARY KEY,
    uid VARCHAR(64) NOT NULL,
    device_name VARCHAR(100) NULL,
    active BOOLEAN DEFAULT TRUE,
    is_authorized BOOLEAN DEFAULT FALSE,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_dev_uid (uid)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 4. TABLA: tb_activations (Solicitudes de activación)
CREATE TABLE IF NOT EXISTS tb_activations (
    id VARCHAR(36) PRIMARY KEY,
    uid VARCHAR(64) NOT NULL,
    code VARCHAR(32) NOT NULL,
    device_uuid VARCHAR(120) NOT NULL,
    fcm_token VARCHAR(512) NOT NULL,
    role VARCHAR(20) NOT NULL,
    received_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    processed BOOLEAN DEFAULT FALSE,
    processed_at DATETIME,
    INDEX idx_act_processed (processed),
    INDEX idx_act_uid (uid),
    UNIQUE idx_unique_request (uid, device_uuid)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 5. TABLA: tb_activations_used (Historial de códigos/cupones consumidos)
CREATE TABLE IF NOT EXISTS tb_activations_used (
    id INT AUTO_INCREMENT PRIMARY KEY,
    uid VARCHAR(64) NOT NULL,
    code VARCHAR(64) NOT NULL,
    device_uuid VARCHAR(128) NOT NULL,
    used_at DATETIME NOT NULL,
    UNIQUE KEY uk_uid_code (uid, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 6. TABLA: tb_activation_rate_limit (Control anti-brute-force)
CREATE TABLE IF NOT EXISTS tb_activation_rate_limit (
    id INT AUTO_INCREMENT PRIMARY KEY,
    ip VARCHAR(64) NOT NULL,
    attempts INT NOT NULL DEFAULT 0,
    block_level INT NOT NULL DEFAULT 0,
    last_attempt DATETIME NOT NULL,
    block_until DATETIME DEFAULT NULL,
    UNIQUE KEY uk_ip (ip)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 7. TABLA: tb_alerts (Alertas emitidas y sincronizadas)
CREATE TABLE IF NOT EXISTS tb_alerts (
    message_id VARCHAR(40) PRIMARY KEY,
    title VARCHAR(160) NOT NULL,
    body TEXT NOT NULL,
    category VARCHAR(32) DEFAULT 'EMERGENCY',
    message_type VARCHAR(32) NULL,
    sender_name VARCHAR(120),
    sender_role VARCHAR(80),
    targets TEXT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    processed BOOLEAN DEFAULT FALSE,
    processed_at DATETIME,
    INDEX idx_alert_processed (processed),
    INDEX idx_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 8. TABLA: tb_cloud_schedules (Programación autónoma en Nube PHP)
CREATE TABLE IF NOT EXISTS tb_cloud_schedules (
    id INT AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    category VARCHAR(64) NOT NULL DEFAULT 'OPERATIONAL',
    targets TEXT NOT NULL,
    send_at DATETIME NOT NULL,
    processed TINYINT(1) NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL,
    processed_at DATETIME DEFAULT NULL,
    INDEX idx_send_processed (processed, send_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 9. TABLAS: tb_geo_profiles & tb_school_zones (Geocercas e Inmuebles)
CREATE TABLE IF NOT EXISTS tb_geo_profiles (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tb_school_zones (
    id INT AUTO_INCREMENT PRIMARY KEY,
    profile_id INT NOT NULL,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(200) DEFAULT '',
    is_master_perimeter BOOLEAN DEFAULT FALSE,
    color VARCHAR(20) DEFAULT '#2563EB',
    coordinates JSON NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (profile_id) REFERENCES tb_geo_profiles(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Idempotent additive upgrade for installations created before these columns existed.
SET @ag_v2_add_zone_description = IF(
    EXISTS(
        SELECT 1
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'tb_school_zones'
          AND COLUMN_NAME = 'description'
    ),
    'SELECT 1',
    CONCAT(
        'ALTER TABLE `tb_school_zones` ADD COLUMN `description` VARCHAR(200) NOT NULL DEFAULT ',
        QUOTE(''),
        ''
    )
);
PREPARE ag_v2_migration_stmt FROM @ag_v2_add_zone_description;
EXECUTE ag_v2_migration_stmt;
DEALLOCATE PREPARE ag_v2_migration_stmt;

SET @ag_v2_add_zone_color = IF(
    EXISTS(
        SELECT 1
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'tb_school_zones'
          AND COLUMN_NAME = 'color'
    ),
    'SELECT 1',
    CONCAT(
        'ALTER TABLE `tb_school_zones` ADD COLUMN `color` VARCHAR(20) NOT NULL DEFAULT ',
        QUOTE('#2563EB'),
        ''
    )
);
PREPARE ag_v2_migration_stmt FROM @ag_v2_add_zone_color;
EXECUTE ag_v2_migration_stmt;
DEALLOCATE PREPARE ag_v2_migration_stmt;
