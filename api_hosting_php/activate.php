<?php
/**
 * Enlace Mágico de Activación Automática - Escuela Agrotécnica N° 717
 * Ruta limpia: https://agrotecnica717.edu.ar/app/activate.php?uid=USR-101&code=ACT-1234
 */

$uid = isset($_GET['uid']) ? trim((string)$_GET['uid']) : '';
$code = isset($_GET['code']) ? trim((string)$_GET['code']) : '';
$auto_approve = isset($_GET['auto_approve']) ? trim((string)$_GET['auto_approve']) : '1';

$play_store_url = "https://play.google.com/store/apps/details?id=com.agrotecnica717.angelguardian";
$deep_link = "angelguardian://activate?uid=" . urlencode($uid) . "&code=" . urlencode($code) . "&auto_approve=" . urlencode($auto_approve);

// Protocolo Oficial Android Intent URL para apertura instantánea en Chrome/Android
$intent_url = "intent://activate?uid=" . urlencode($uid) . "&code=" . urlencode($code) . "&auto_approve=" . urlencode($auto_approve) . "#Intent;scheme=angelguardian;package=com.agrotecnica717.angelguardian;S.browser_fallback_url=" . urlencode($play_store_url) . ";end";

if (empty($uid) || empty($code)) {
    header("Location: " . $play_store_url);
    exit;
}
?>
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Ángel Guardián - Escuela Agrotécnica N° 717</title>

    <!-- OpenGraph Meta Tags para Vista Previa en WhatsApp -->
    <meta property="og:title" content="🛡️ Activación de Cuenta - Escuela Agrotécnica 717">
    <meta property="og:description" content="Sincronización oficial del sistema Ángel Guardián para la comunidad de la Escuela 717. Presiona para vincular tu App.">
    <meta property="og:image" content="https://agrotecnica717.edu.ar/public/Assets/Imagenes/logo.webp">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Escuela Agrotécnica N° 717">
    <meta name="theme-color" content="#139b36">

    <link rel="icon" href="../public/Assets/Imagenes/logo.webp" type="image/webp">
    <style>
        :root {
            --agro-green: #139b36;
            --agro-green-hover: #0e7829;
            --agro-dark: #091a10;
            --agro-card: #12281a;
            --agro-border: #1b432a;
            --agro-text: #f0fdf4;
            --agro-muted: #86efac;
            --agro-gold: #fef08a;
        }

        body {
            font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background-color: var(--agro-dark);
            color: var(--agro-text);
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            margin: 0;
            padding: 20px;
            box-sizing: border-box;
        }

        .card {
            background-color: var(--agro-card);
            border-radius: 20px;
            padding: 36px 28px;
            max-width: 400px;
            width: 100%;
            text-align: center;
            box-shadow: 0 20px 40px rgba(0, 0, 0, 0.6);
            border: 1px solid var(--agro-border);
        }

        .logo-img {
            width: 80px;
            height: 80px;
            object-fit: contain;
            margin-bottom: 16px;
        }

        h1 {
            font-size: 22px;
            font-weight: 700;
            margin: 0 0 6px 0;
            color: var(--agro-text);
        }

        .subtitle {
            font-size: 13px;
            color: var(--agro-muted);
            margin-bottom: 24px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            font-weight: 600;
        }

        p {
            font-size: 14px;
            color: #bbf7d0;
            line-height: 1.5;
            margin-bottom: 24px;
        }

        .badge {
            background-color: #0d1f14;
            padding: 12px 16px;
            border-radius: 10px;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            color: var(--agro-gold);
            font-size: 14px;
            margin-bottom: 24px;
            word-break: break-all;
            border: 1px solid var(--agro-border);
        }

        .btn {
            display: inline-block;
            background-color: var(--agro-green);
            color: #ffffff;
            text-decoration: none;
            padding: 16px 24px;
            border-radius: 12px;
            font-weight: 700;
            font-size: 14px;
            transition: background-color 0.2s, transform 0.1s;
            width: 100%;
            box-sizing: border-box;
            border: none;
            box-shadow: 0 4px 12px rgba(19, 155, 54, 0.3);
            line-height: 1.4;
        }

        .btn:hover {
            background-color: var(--agro-green-hover);
        }

        .btn:active {
            transform: scale(0.98);
        }
    </style>
</head>
<body>
    <div class="card">
        <img src="https://agrotecnica717.edu.ar/public/Assets/Imagenes/logo.webp" alt="Logo Escuela Agrotécnica 717" class="logo-img" onerror="this.style.display='none'">
        <h1>Ángel Guardián</h1>
        <div class="subtitle">Escuela Agrotécnica N° 717</div>

        <p>Redirigiendo a Ángel Guardián para la activación de tu cuenta institucional...</p>

        <div class="badge">
            Identificador: <strong><?php echo htmlspecialchars($uid); ?></strong>
        </div>

        <a id="openBtn" href="<?php echo htmlspecialchars($intent_url); ?>" class="btn">Si la App no se abre automáticamente, toca aquí</a>

        <div style="font-size: 12px; color: var(--agro-muted); margin-top: 16px; line-height: 1.4;">
            Si aún no tienes la App instalada, serás redirigido a la Google Play Store.
        </div>
    </div>

    <script>
        // Lanzamiento mediante protocolo nativo Android Intent URL
        window.location.href = "<?php echo $intent_url; ?>";
    </script>
</body>
</html>
