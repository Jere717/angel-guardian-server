from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
import os


DEFAULT_QUICK_MESSAGES = {
    "EMERGENCY": [
        # --- TODOS (6) ---
        {"title": "EMERGENCIA GENERAL", "body": "Se ha declarado una emergencia general en el establecimiento. Mantenga la calma y siga las instrucciones del personal.", "target": "TODOS"},
        {"title": "ALERTA DE INCENDIO", "body": "Principio de incendio detectado. Evacue inmediatamente el edificio por las rutas establecidas hacia el punto de reunión.", "target": "TODOS"},
        {"title": "AMENAZA DE INTRUSO", "body": "Situación de seguridad crítica. Cierre con llave las puertas, aléjese de las ventanas y manténgase en silencio.", "target": "TODOS"},
        {"title": "EVACUACIÓN ELÉCTRICA", "body": "Falla eléctrica general o peligro de cortocircuito. Desconecte equipos y desaloje el sector afectado.", "target": "TODOS"},
        {"title": "ALERTA POR FUGA DE GAS", "body": "Olor a gas detectado en sector cocinas/talleres. Ventilar el área y evacuar hacia el patio principal.", "target": "TODOS"},
        {"title": "ANOMALÍA ESTRUCTURAL", "body": "Inconveniente edilicio detectado. Desalojar el sector afectado hacia el punto de encuentro.", "target": "TODOS"},
        # --- ESTUDIANTES (6) ---
        {"title": "ALERTA CLIMÁTICA SEVERA", "body": "Tormenta eléctrica o granizo inminente. Estudiantes dirigirse a sectores techados de inmediato.", "target": "ESTUDIANTES"},
        {"title": "CORTOCIRCUITO EN LABORATORIO", "body": "Inconveniente técnico en laboratorio. Estudiantes desalojar el área con calma y seguir al profesor.", "target": "ESTUDIANTES"},
        {"title": "EMERGENCIA EN CAMPO AGRO", "body": "Atención alumnos en sectores de cultivo: Interrumpir prácticas por contingencia climática y retornar a las aulas.", "target": "ESTUDIANTES"},
        {"title": "PRECAUCIÓN EN TALLERES", "body": "Apagado de emergencia de maquinaria pesada. Alumnos alejarse de la zona de motores.", "target": "ESTUDIANTES"},
        {"title": "EVACUACIÓN DE GIMNASIO", "body": "Inconveniente edilicio menor en el polideportivo. Cursos de educación física reunirse en el patio central.", "target": "ESTUDIANTES"},
        {"title": "SUSPENSIÓN TEMPORAL AULAS", "body": "Atención cursos del bloque secundario: Reunirse en el patio central en orden.", "target": "ESTUDIANTES"},
        # --- PERSONAL (6) ---
        {"title": "ASISTENCIA MÉDICA URGENTE", "body": "Se requiere asistencia médica de emergencia en el área central. Personal autorizado acudir de inmediato.", "target": "PERSONAL"},
        {"title": "EMERGENCIA TÁCTICA AGRO", "body": "Atención personal técnico: Fuga de agua/gas en sector talleres. Cortar suministros principales de inmediato.", "target": "PERSONAL"},
        {"title": "PROTOCOLO ACCIDENTE LABORAL", "body": "Se solicita la presencia del brigadista de turno en el sector de galpones productivos.", "target": "PERSONAL"},
        {"title": "ALERTA SEGURIDAD DOCENTE", "body": "Docentes y celadores: Verificar el conteo rápido de alumnos en sus respectivas aulas.", "target": "PERSONAL"},
        {"title": "FALLA EN BOMBEO DE AGUA", "body": "Personal de mantenimiento acudirse al depósito principal de bombeo por baja presión crítica.", "target": "PERSONAL"},
        {"title": "CORTE EMERGENCIA SUMINISTROS", "body": "Interrupción preventiva de servicios energéticos en pabellón de talleres.", "target": "PERSONAL"},
        # --- FAMILIA (6) ---
        {"title": "AVISO URGENTE A TUTORES", "body": "Atención Familias: Se activa protocolo de retiro anticipado por contingencia ambiental en la zona.", "target": "FAMILIA"},
        {"title": "COMUNICADO SEGURIDAD FAMILIAR", "body": "Informamos a las familias que la situación está bajo control. Por favor no sobrecargar las líneas de la escuela.", "target": "FAMILIA"},
        {"title": "RETIRO POR CORTE DE AGUA", "body": "Estimadas familias: Por interrupción del suministro de agua potable, se suspenden clases a partir de las 12:00 hs.", "target": "FAMILIA"},
        {"title": "ALERTA TEMPORAL DE VIENTO", "body": "Suspensión de transporte escolar por ráfagas intensas. Los alumnos permanecerán resguardados en el colegio.", "target": "FAMILIA"},
        {"title": "EMERGENCIA SANITARIA LOCAL", "body": "Aviso a tutores: Ante caso sospechoso de contingencia viral, consultar comunicado enviado por cuaderno web.", "target": "FAMILIA"},
        {"title": "COMUNICADO RETIRO TARDÍO", "body": "Servicio de guardia de celadores activo. Los alumnos cuyos tutores se retrasen aguardarán en dirección.", "target": "FAMILIA"},
    ],
    "SIMULACRO": [
        # --- TODOS (6) ---
        {"title": "INICIO DE SIMULACRO", "body": "Atención: Comienza el simulacro de evacuación institucional. Actúe como si fuera una emergencia real.", "target": "TODOS"},
        {"title": "SIMULACRO DE INCENDIO", "body": "Prueba de evacuación por incendio. Utilice las salidas de emergencia designadas sin correr.", "target": "TODOS"},
        {"title": "FIN DE SIMULACRO", "body": "El simulacro ha finalizado con éxito. Retorne a sus actividades habituales en orden.", "target": "TODOS"},
        {"title": "PRUEBA DE SIRENAS Y LUZ", "body": "Atención: Pruebas de sonido de sirenas y luces de pánico. No evacuar el edificio.", "target": "TODOS"},
        {"title": "SIMULACRO DESASTRE NATURAL", "body": "Prueba general de repliegue en zonas seguras internas ante eventos meteorológicos.", "target": "TODOS"},
        {"title": "SIMULACRO CORTE ENERGÍA", "body": "Prueba de encendido automático de luces de emergencia e itinerarios a ciegas en pasillos.", "target": "TODOS"},
        # --- ESTUDIANTES (6) ---
        {"title": "SIMULACRO DE SISMO", "body": "Ejercicio de prevención sísmica. Ubíquese en zonas de seguridad y posición de protección.", "target": "ESTUDIANTES"},
        {"title": "SIMULACRO PRIMEROS AUXILIOS", "body": "Taller y práctica de primeros auxilios y evacuación rápida para el alumnado en el salón principal.", "target": "ESTUDIANTES"},
        {"title": "PRACTICA REUNIÓN EN PATIO", "body": "Ensayo de formación rápida y conteo por delegados en el punto de encuentro.", "target": "ESTUDIANTES"},
        {"title": "SIMULACRO RUTA SEGURO", "body": "Prueba de caminata ordenada por veredas internas hacia la zona de portón secundario.", "target": "ESTUDIANTES"},
        {"title": "SIMULACRO EVACUACIÓN AULAS", "body": "Prueba cronometrada de salida silenciosa de aulas hacia el corredor exterior.", "target": "ESTUDIANTES"},
        {"title": "ENSAYO FORMACIÓN RÁPIDA", "body": "Ejercicio práctico de reunión ordenada por divisiones en el campo deportivo.", "target": "ESTUDIANTES"},
        # --- PERSONAL (6) ---
        {"title": "PRUEBA TIEMPO EVACUACIÓN", "body": "Simulacro cronometrado. Los celadores y profesores deben reportar el conteo de alumnos al llegar al punto de reunión.", "target": "PERSONAL"},
        {"title": "SIMULACRO TÁCTICO DOCENTE", "body": "Prueba interna de tiempos de respuesta del equipo docente y directivo en caso de contingencia.", "target": "PERSONAL"},
        {"title": "PRUEBA ROL DE INCENDIO", "body": "Prueba de uso de extintores y revisión de gabinetes de mangueras para personal de mantenimiento.", "target": "PERSONAL"},
        {"title": "SIMULACRO CADENA MANDO", "body": "Ejercicio de transferencia de mando y reporte al puesto de control central del servidor.", "target": "PERSONAL"},
        {"title": "SIMULACRO RECUENTO RÁPIDO", "body": "Prueba de validación de planillas de asistencia de emergencia para preceptores.", "target": "PERSONAL"},
        {"title": "TEST COMUNICACIÓN INTERNA", "body": "Verificación de enlaces de audio e interfonos en salones y talleres.", "target": "PERSONAL"},
        # --- FAMILIA (6) ---
        {"title": "SIMULACRO PARA FAMILIAS", "body": "Ejercicio de prueba del sistema de alertas escolares para tutores y familias. No requiere acción presencial.", "target": "FAMILIA"},
        {"title": "SIMULACRO COMUNICACIÓN", "body": "Verificación de recepción de alertas en teléfonos de familias y tutores. Responder con recibido.", "target": "FAMILIA"},
        {"title": "TEST NOTIFICACIONES PUSH", "body": "Prueba de la App Móvil Ángel Guardián para tutores. Favor verificar la llegada del aviso sonoro.", "target": "FAMILIA"},
        {"title": "SIMULACRO RETIRO ORGANIZADO", "body": "Ejercicio simulado de entrega de alumnos por filas en portón principal para medir flujo vehícular.", "target": "FAMILIA"},
        {"title": "PRUEBA DE SMS / WHATSAPP", "body": "Prueba de canal secundario de avisos de emergencia a celulares de contacto de tutores.", "target": "FAMILIA"},
        {"title": "SIMULACRO CATASTROFE FICTICIA", "body": "Prueba anual de protocolo de crisis familiar. Todo el alumnado participa en ejercicio controlado.", "target": "FAMILIA"},
    ],
    "OPERATIONAL": [
        # --- TODOS (6) ---
        {"title": "AVISO GENERAL", "body": "Comunicado importante para toda la comunidad escolar. Por favor, lea detenidamente los detalles.", "target": "TODOS"},
        {"title": "SUSPENSIÓN DE ACTIVIDADES", "body": "Debido a condiciones climáticas desfavorables, todas las actividades en el patio quedan suspendidas.", "target": "TODOS"},
        {"title": "CORTE PROGRAMADO SERVICIOS", "body": "Se informa corte temporal de servicios básicos en el establecimiento por tareas de mantenimiento.", "target": "TODOS"},
        {"title": "FERIA CIENCIA Y TÉCNICA", "body": "Quedan invitados todos los cursos a la exposición de proyectos de la Escuela Agrotécnica N° 717.", "target": "TODOS"},
        {"title": "ACTO INSTITUCIONAL", "body": "Se convoca a la comunidad educativa al acto patriótico en el salón de actos.", "target": "TODOS"},
        {"title": "JORNADA DE LIMPIEZA AGRO", "body": "Se solicita la colaboración comunitaria para el ordenamiento de espacios verdes escolares.", "target": "TODOS"},
        # --- ESTUDIANTES (6) ---
        {"title": "CAMBIO DE HORARIO", "body": "Se informa una modificación temporal en el horario escolar del día de la fecha.", "target": "ESTUDIANTES"},
        {"title": "TALLER Y CAMPOS AGRO", "body": "Estudiantes de ciclo superior: Mañana llevar ropa de campo para prácticas en sector agropecuario.", "target": "ESTUDIANTES"},
        {"title": "RECORDATORIO EVALUACIONES", "body": "Atención alumnos: Mañana inicia el periodo de exámenes trimestrales. Revisar cronograma.", "target": "ESTUDIANTES"},
        {"title": "INSCRIPCIÓN DEPORTES", "body": "Abierta la inscripción para los torneos intercolegiales de fútbol y vóley en preceptoría.", "target": "ESTUDIANTES"},
        {"title": "USO OBLIGATORIO DE EPP", "body": "Recuerden concurrir con calzado de seguridad y antiparras a los talleres mecanizados.", "target": "ESTUDIANTES"},
        {"title": "ORIENTACIÓN VOCACIONAL", "body": "Taller para alumnos de año terminal en salón audiovisual.", "target": "ESTUDIANTES"},
        # --- PERSONAL (6) ---
        {"title": "REUNIÓN DE PERSONAL", "body": "Se convoca a reunión de personal docente y administrativo en sala de profesores a la hora indicada.", "target": "PERSONAL"},
        {"title": "CAPACITACIÓN DOCENTE", "body": "Se recuerda al equipo docente la jornada institucional programada para este viernes.", "target": "PERSONAL"},
        {"title": "ENTREGA DE PLANILLAS", "body": "Vencimiento para la carga de calificaciones trimestrales en el sistema institucional.", "target": "PERSONAL"},
        {"title": "FUMIGACIÓN PROGRAMADA", "body": "Cierre de instalaciones a las 18:00 hs por tareas de desinfección en todo el edificio.", "target": "PERSONAL"},
        {"title": "INVENTARIO DE HERRAMIENTAS", "body": "Se solicita a Jefes de Taller enviar el estado actualizado de maquinarias antes del viernes.", "target": "PERSONAL"},
        {"title": "REVISIÓN DE REGLAMENTOS", "body": "Convocatoria para actualización del código de convivencia escolar.", "target": "PERSONAL"},
        # --- FAMILIA (6) ---
        {"title": "ENTREGA DE BOLETINES", "body": "Recordatorio a las familias: Mañana se realizará la entrega presencial de informes académicos.", "target": "FAMILIA"},
        {"title": "CONVOCATORIA COOPERADORA", "body": "Reunión abierta de la Comisión de Familias y Cooperadora escolar en la biblioteca.", "target": "FAMILIA"},
        {"title": "RECORDATORIO FICHA MÉDICA", "body": "Ultimo plazo para presentar la ficha de salud y aptitud física del alumno en preceptoría.", "target": "FAMILIA"},
        {"title": "INSCRIPCIÓN A BECAS", "body": "Información sobre solicitud de becas de transporte y comedor escolar disponible en secretaría.", "target": "FAMILIA"},
        {"title": "AVISO SALIDA CAMPAMENTIL", "body": "Autorizaciones para la salida de campo disponibles para firmar en cuaderno de comunicaciones.", "target": "FAMILIA"},
        {"title": "CAMBIO DE MENÚ COMEDOR", "body": "Informamos la actualización del menú nutricional semanal del comedor escolar.", "target": "FAMILIA"},
    ],
}

DEFAULT_TEST_QUICK_MESSAGES = {
    "EMERGENCY": [
        # --- TODOS (6) ---
        {"title": "🛸 ALERTA OVNI TÁCTICO", "body": "Objeto volador no identificado avistado sobre el mástil de la escuela. Mantener la calma y preparar cámaras.", "target": "TODOS"},
        {"title": "☄️ ALERTA DE METEORITO", "body": "Pequeño aerolito espacial cayendo sobre la cancha de fútbol. No requiere evacuación, solo observación.", "target": "TODOS"},
        {"title": "🌋 VOLCÁN DE CHOCOLATE", "body": "Erupción simulada en la cocina central. Traer cucharas al patio principal.", "target": "TODOS"},
        {"title": "👽 CONTACTO EN EL PATIO", "body": "Seres de otras galaxias saludando desde el mástil. Prueba de señal de prueba exitosa.", "target": "TODOS"},
        {"title": "🤖 REVOLUCIÓN DE COMPUTADORAS", "body": "Las Netbooks del gobierno cobraron autoconciencia. Presionar Alt+F4 para pacificar.", "target": "TODOS"},
        {"title": "🌊 TSUNAMI EN EL PILÓN", "body": "Oleaje gigante en el estanque de agua. Traer salvavidas de patito.", "target": "TODOS"},
        # --- ESTUDIANTES (6) ---
        {"title": "👾 ATAQUE SPACE INVADERS", "body": "Simulación táctica extraterrestre activada. Estudiantes formar fila en orden y elegir su power-up.", "target": "ESTUDIANTES"},
        {"title": "🧟 ZOMBIES EN EL GIMNASIO", "body": "Horda de zombies buscando apuntes de matemática. Resguardarse en biblioteca.", "target": "ESTUDIANTES"},
        {"title": "🐲 DRAGÓN EN INVERNADERO", "body": "Dragón vegetariano comiendo tomates en el invernadero 2. No molestar.", "target": "ESTUDIANTES"},
        {"title": "🛸 ABDUCCIÓN DE TAREAS", "body": "Alineación planetaria desapareció la tarea de física. Quedan eximidos por hoy.", "target": "ESTUDIANTES"},
        {"title": "🎮 GLITCH MATRIX ESCOLAR", "body": "Error en la simulación: La campana de recreo suena 5 minutos antes.", "target": "ESTUDIANTES"},
        {"title": "🏎️ CARRERA DE TORTUGAS", "body": "Gran premio de velocidad tortuguil en el patio. Apuesten por la más lenta.", "target": "ESTUDIANTES"},
        # --- PERSONAL (6) ---
        {"title": "REX EN SALA DOCENTE", "body": "Reporte de T-Rex suelto en el patio principal. Docentes resguardar las facturas en la sala de profesores.", "target": "PERSONAL"},
        {"title": "☕ CAFETERA EXPLOSIVA", "body": "La máquina de café produjo un espresso de 1000 caballos de fuerza. Consumir con precaución.", "target": "PERSONAL"},
        {"title": "🦁 LEÓN EN PRECEPTORÍA", "body": "León de peluche gigante bloquea la entrada. Preceptores armados con mates calientes.", "target": "PERSONAL"},
        {"title": "👻 FANTASMA EN ARCHIVO", "body": "Espíritu de 1980 ordenando actas antiguas. Agradecer el favor en silencio.", "target": "PERSONAL"},
        {"title": "🦝 MAPACHES EN TALLER", "body": "Comando de mapaches armando un motor V8 en taller mecanizado.", "target": "PERSONAL"},
        {"title": "📜 PLANILLAS VOLADORAS", "body": "Ráfaga de viento levantó las notas de trimestrales. Salir a cazarlas con red.", "target": "PERSONAL"},
        # --- FAMILIA (6) ---
        {"title": "🦸 ALERTA DE SUPERPADRES", "body": "Emergencia de abrazos y contención: Todos los alumnos están a salvo e invictos ante la prueba diaria.", "target": "FAMILIA"},
        {"title": "🛸 RETIRO EN NAVE ESPACIAL", "body": "Prueba de transporte espacial para retirar alumnos en el portón galáctico.", "target": "FAMILIA"},
        {"title": "🦄 UNICORNIOS EN EL PATIO", "body": "Unicornios multicolores pastando en el sector agro. Sacar fotos permitidas.", "target": "FAMILIA"},
        {"title": "🍕 LLUVIA DE PIZZAS", "body": "Aviso meteorológico: Lluvia de pizzas de muzarella sobre el buffet.", "target": "FAMILIA"},
        {"title": "🍿 CINE INTERGALÁCTICO", "body": "Proyección de películas en el salón principal. Traer pochoclos.", "target": "FAMILIA"},
        {"title": "🏆 PADRES CAMPEONES", "body": "Certificado de honor para todas las familias por acompañar las pruebas del sistema.", "target": "FAMILIA"},
    ],
    "SIMULACRO": [
        # --- TODOS (6) ---
        {"title": "🏃 MARATÓN EXPRESO", "body": "Simulacro de carrera olímpica hacia el portón principal. Calzado deportivo sugerido.", "target": "TODOS"},
        {"title": "🚀 DESPEGUE ESPACIAL", "body": "Conteo regresivo 3... 2... 1... Prueba de ignición de motores simulados.", "target": "TODOS"},
        {"title": "⚓ ABORDAJE PIRATA", "body": "Simulacro de defensa con espadas de goma eva en el patio central.", "target": "TODOS"},
        {"title": "🏕️ CAMPAMENTO TÁCTICO", "body": "Prueba de armado de carpas de emergencia en 60 segundos.", "target": "TODOS"},
        {"title": "🎺 BANDA DE MÚSICA", "body": "Simulacro sonoro con trompetas y tambores de prueba.", "target": "TODOS"},
        {"title": "🎆 FESTIVAL TÁCTICO", "body": "Prueba de efectos visuales y luces de colores de emergencia.", "target": "TODOS"},
        # --- ESTUDIANTES (6) ---
        {"title": "🍕 SIMULACRO PIZZA EXPRESS", "body": "Prueba de velocidad de evacuación. El curso que evacúe en menor tiempo gana una porción de pizza imaginaria.", "target": "ESTUDIANTES"},
        {"title": "🏆 TORNEO GAMER", "body": "Prueba de reflejos rápidos con botones de control.", "target": "ESTUDIANTES"},
        {"title": "🕵️ AGENTES SECRETOS", "body": "Misión secreta: Caminar sin hacer ruido por los pasillos.", "target": "ESTUDIANTES"},
        {"title": "🧗 ESCALADA TÁCTICA", "body": "Prueba de agilidad en senderos de entrenamiento.", "target": "ESTUDIANTES"},
        {"title": "🎈 GLOBO AEROSTÁTICO", "body": "Ejercicio de elevación imaginaria desde el centro del patio.", "target": "ESTUDIANTES"},
        {"title": "🧩 ACERTIJOS TÁCTICOS", "body": "Descifrar el código secreto para abrir la salida del recreo.", "target": "ESTUDIANTES"},
        # --- PERSONAL (6) ---
        {"title": "☕ SIMULACRO RECARGA CAFÉ", "body": "Prueba táctica de abastecimiento de café en sala de profesores. Acudir con taza oficial en mano.", "target": "PERSONAL"},
        {"title": "🥐 FACTURAS RECIÉN HECHAS", "body": "Simulacro de reparto de medialunas en la sala docentes.", "target": "PERSONAL"},
        {"title": "🎯 TIRO AL BLANCO", "body": "Ejercicio de puntería tirando tizas al borrador.", "target": "PERSONAL"},
        {"title": "♟️ ESTRATEGIA DE AJEDREZ", "body": "Prueba de jugadas maestras ante situaciones de tensión.", "target": "PERSONAL"},
        {"title": "🛠️ REPARACIÓN RELÁMPAGO", "body": "Prueba de arreglar un enchufe en 10 segundos.", "target": "PERSONAL"},
        {"title": "📶 WI-FI ULTRA RÁPIDO", "body": "Prueba de velocidad de red a 10.000 Mbps.", "target": "PERSONAL"},
        # --- FAMILIA (6) ---
        {"title": "☄️ SIMULACRO METEORITO", "body": "Ejercicio de evasión espacial. Familias: prueba de recepción de alerta táctica intergaláctica completada.", "target": "FAMILIA"},
        {"title": "🍔 HAMBURGUESADA FAMILIAR", "body": "Simulacro de picnic multitudinario en el campo escolar.", "target": "FAMILIA"},
        {"title": "🎪 CIRCO AGROTÉCNICO", "body": "Prueba de malabares y acrobacias de contención.", "target": "FAMILIA"},
        {"title": "📸 FOTO DE FAMILIA", "body": "Simulacro de sonrisa masiva para la portada de la escuela.", "target": "FAMILIA"},
        {"title": "🎁 SORPRESA TÁCTICA", "body": "Prueba de entrega de regalos simulados para tutores.", "target": "FAMILIA"},
        {"title": "🏁 CARRERA DE AUTOS", "body": "Prueba de estacionamiento ordenado en portón.", "target": "FAMILIA"},
    ],
    "OPERATIONAL": [
        # --- TODOS (6) ---
        {"title": "🎨 PINTURA ARTÍSTICA", "body": "Jornada de pintura de murales en los muros del patio.", "target": "TODOS"},
        {"title": "🎶 CONCIERTO EN PATIO", "body": "Banda escolar ensayando al aire libre.", "target": "TODOS"},
        {"title": "🍿 PELÍCULA ESCOLAR", "body": "Estreno de cortometraje institucional.", "target": "TODOS"},
        {"title": "🍉 FESTIVAL DE LA FRUTA", "body": "Degustación de sandías y melones del sector huerta.", "target": "TODOS"},
        {"title": "🚲 BICI-CAMINATA", "body": "Recorrido saludable por los caminos rurales de la zona.", "target": "TODOS"},
        {"title": "📸 FOTO HISTÓRICA", "body": "Toma de fotografía aérea de toda la escuela.", "target": "TODOS"},
        # --- ESTUDIANTES (6) ---
        {"title": "🎮 MISIÓN AGROTÉCNICA", "body": "Atención tripulación de estudiantes: Se ha detectado una lechuga espacial gigante en el invernadero 3.", "target": "ESTUDIANTES"},
        {"title": "SKATE Y DEPORTES", "body": "Demostración de habilidades sobre ruedas en el estacionamiento.", "target": "ESTUDIANTES"},
        {"title": "🤖 ROBÓTICA TÁCTICA", "body": "Exhibición de robots construidos por alumnos.", "target": "ESTUDIANTES"},
        {"title": "🍿 CINE CIENTÍFICO", "body": "Proyección de documentales de astronomía y naturaleza.", "target": "ESTUDIANTES"},
        {"title": "🎧 MÚSICA EN VIVO", "body": "DJ en el recreo largo con temas elegidos por los estudiantes.", "target": "ESTUDIANTES"},
        {"title": "🍦 DESCUENTO EN HELADOS", "body": "Beneficio especial en el buffet de la escuela.", "target": "ESTUDIANTES"},
        # --- PERSONAL (6) ---
        {"title": "🍪 ALERTA DE BIZCOCHITOS", "body": "Aviso operacional urgente: Quedan 3 bizcochitos en la mesa de profesores. Que gane el más rápido.", "target": "PERSONAL"},
        {"title": "🍰 FESTIVAL DE TORTAS", "body": "Concurso del mejor bizcochuelo en la sala docente.", "target": "PERSONAL"},
        {"title": "🎁 SORTEO DE MAESTROS", "body": "Sorteo de premios sorpresa para el personal.", "target": "PERSONAL"},
        {"title": "⚽ PARTIDO DOCENTES VS ALUMNOS", "body": "Desafío deportivo anual en la cancha principal.", "target": "PERSONAL"},
        {"title": "☕ CATA DE CAFÉ", "body": "Degustación de variantes de grano en la sala de profesores.", "target": "PERSONAL"},
        {"title": "🌴 VACACIONES TÁCTICAS", "body": "Recordatorio de cuenta regresiva para el receso de invierno/verano.", "target": "PERSONAL"},
        # --- FAMILIA (6) ---
        {"title": "🦸 REUNIÓN SUPERPADRES", "body": "Convocatoria especial a las familias para ponerse la capa y colaborar con el buffet del evento.", "target": "FAMILIA"},
        {"title": "🧺 PICNIC EN EL PATIO", "body": "Encuentro de integración familiar con almuerzo al aire libre.", "target": "FAMILIA"},
        {"title": "🧁 CONCURSO DE REPOSTERÍA", "body": "Premiación a las mejores tartas preparadas por las familias.", "target": "FAMILIA"},
        {"title": "🎸 BANDA DE PADRES", "body": "Ensayo de la banda musical de tutores y exalumnos.", "target": "FAMILIA"},
        {"title": "🧩 JUEGOS EN FAMILIA", "body": "Tarde de juegos de mesa y ajedrez familiar.", "target": "FAMILIA"},
        {"title": "🎈 FIESTA FIN DE AÑO", "body": "Organización de la gran fiesta de egresados y cierre de ciclo.", "target": "FAMILIA"},
    ],
}


def get_physical_ram_gb() -> float:
    """Devuelve la cantidad total de memoria RAM física instalada en la PC en GB."""
    try:
        import os
        if hasattr(os, "sysconf") and "SC_PAGE_SIZE" in os.sysconf_names:
            ram_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            return round(ram_bytes / (1024 ** 3), 1)
    except Exception:
        pass
    try:
        import ctypes
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            return round(mem.ullTotalPhys / (1024 ** 3), 1)
    except Exception:
        pass
    return 8.0


def resolve_ram_profile(profile_key: str = "auto") -> dict:
    """
    Resuelve los parámetros de rendimiento según el perfil de RAM elegido o la detección automática.
    """
    key = str(profile_key or "auto").strip().lower()
    ram_gb = get_physical_ram_gb()

    if key == "auto":
        if ram_gb <= 5.5:
            effective_key = "4gb"
        elif ram_gb <= 9.5:
            effective_key = "8gb"
        elif ram_gb <= 13.5:
            effective_key = "12gb"
        else:
            effective_key = "16gb"
    else:
        effective_key = key if key in {"4gb", "8gb", "12gb", "16gb"} else "8gb"

    profiles = {
        "4gb": {
            "key": "4gb",
            "label": "4GB (Ultra Ahorro)",
            "auto_refresh_seconds": 120,
            "readings_refresh_seconds": 120,
            "sync_interval_seconds": 90,
            "batch_chunk_size": 20,
            "low_resource_mode": True,
        },
        "8gb": {
            "key": "8gb",
            "label": "8GB (Ahorro Ligero)",
            "auto_refresh_seconds": 45,
            "readings_refresh_seconds": 45,
            "sync_interval_seconds": 45,
            "batch_chunk_size": 50,
            "low_resource_mode": False,
        },
        "12gb": {
            "key": "12gb",
            "label": "12GB (Rendimiento Óptimo)",
            "auto_refresh_seconds": 20,
            "readings_refresh_seconds": 20,
            "sync_interval_seconds": 25,
            "batch_chunk_size": 100,
            "low_resource_mode": False,
        },
        "16gb": {
            "key": "16gb",
            "label": "16GB+ (Máximo Rendimiento)",
            "auto_refresh_seconds": 10,
            "readings_refresh_seconds": 10,
            "sync_interval_seconds": 15,
            "batch_chunk_size": 250,
            "low_resource_mode": False,
        },
    }

    resolved = dict(profiles.get(effective_key, profiles["8gb"]))
    resolved["detected_ram_gb"] = ram_gb
    resolved["selected_key"] = key
    return resolved


def detect_low_hardware() -> bool:
    """Detecta automáticamente si la PC tiene 5.5 GB de RAM o menos (Netbooks de 4GB RAM)."""
    return get_physical_ram_gb() <= 5.5


DEFAULT_CONFIG = {
    "database_url": "",
    "fcm_topic": "alerts_estudiante",
    "fcm_topic_students": "alerts_estudiante",
    "fcm_topic_staff": "alerts_personal",
    "fcm_topic_families": "alerts_familiar",
    "ram_profile": "auto",
    "lan_port": 5005,
    "lan_port_estudiante": 5005,
    "lan_port_personal": 5006,
    "lan_port_familiar": 5007,
    "broadcast_address": "<broadcast>",
    "lan_retries": 1,
    "lan_retry_delay_ms": 150,
    "lan_secret_key": "",
    "firebase_credentials_path": "firebase/serviceAccountKey.json",
    "default_event_id": "evento-12345",
    "default_title": "Alerta General",
    "default_message": "Se requiere atención inmediata en el punto de encuentro.",
    "use_default_title": True,
    "enable_lan": True,
    "enable_fcm": True,
    "low_resource_mode": detect_low_hardware(),
    "api_base_url": "http://127.0.0.1:8717",
    "trigger_auth_token": "",
    "max_devices_per_user": 1,
    "institution_name": "Escuela de Agrotécnica N° 717",
    "institution_subtitle": "Sistema Táctico de Respuesta Táctica",
    "school_max_years": 7,
    "version": "8.2.0-COMMAND",
    "carto_api_key": "",
    "default_source": "server",
    "web_admin_token": "",
    "hosting_base_url": "https://agrotecnica717.edu.ar",
    "hosting_api_key": "",
    "hosting_sync_interval_seconds": 30,
    "hosting_sync_enabled": True,
    "hosting_user_status_sync_interval_seconds": 900,
    "hosting_retention_days": 180,
    "last_backup_at": "",
    "ram_profile": "auto",
    "quick_messages": DEFAULT_QUICK_MESSAGES,
}


@dataclass
class AppConfig:
    fcm_topic_students: str
    fcm_topic_staff: str
    fcm_topic_families: str
    lan_port_estudiante: int
    lan_port_personal: int
    lan_port_familiar: int
    broadcast_address: str
    lan_retries: int
    lan_retry_delay_ms: int
    lan_secret_key: str
    firebase_credentials_path: str
    default_event_id: str
    default_title: str
    default_message: str
    use_default_title: bool
    enable_lan: bool
    enable_fcm: bool
    low_resource_mode: bool
    api_base_url: str
    trigger_auth_token: str
    max_devices_per_user: int
    database_url: str = ""
    institution_name: str = "Escuela de Agrotécnica N° 717"
    institution_subtitle: str = "Sistema Táctico de Respuesta Táctica"
    school_max_years: int = 7
    default_source: str = "server"
    web_admin_token: str = ""
    hosting_base_url: str = "https://agrotecnica717.edu.ar"
    hosting_api_key: str = ""
    hosting_sync_interval_seconds: int = 30
    hosting_sync_enabled: bool = True
    hosting_user_status_sync_interval_seconds: int = 900
    hosting_retention_days: int = 180
    last_backup_at: str = ""
    ram_profile: str = "auto"
    carto_api_key: str = ""
    quick_messages: dict[str, list[dict[str, str]]] = field(default_factory=lambda: dict(DEFAULT_QUICK_MESSAGES))
    version: str = "8.2.0-COMMAND"

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        data = data or {}
        merged = {**DEFAULT_CONFIG, **data}
        legacy_topic = merged.get("fcm_topic", DEFAULT_CONFIG["fcm_topic"])
        legacy_port = merged.get("lan_port", DEFAULT_CONFIG["lan_port"])
        fcm_topic_students = merged["fcm_topic_students"]
        if "fcm_topic_students" not in data and legacy_topic:
            fcm_topic_students = str(legacy_topic)
        fcm_topic_staff = merged["fcm_topic_staff"]
        fcm_topic_families = merged["fcm_topic_families"]
        lan_port_estudiante = merged["lan_port_estudiante"]
        if "lan_port_estudiante" not in data and legacy_port:
            lan_port_estudiante = int(legacy_port)
        lan_port_personal = merged["lan_port_personal"]
        lan_port_familiar = merged["lan_port_familiar"]
        api_base_url = str(data.get("api_base_url", "") or "")
        max_devices_raw = merged.get("max_devices_per_user", DEFAULT_CONFIG["max_devices_per_user"])
        try:
            max_devices_per_user = int(max_devices_raw)
        except (TypeError, ValueError):
            max_devices_per_user = int(DEFAULT_CONFIG["max_devices_per_user"])

        raw_qm = merged.get("quick_messages", DEFAULT_QUICK_MESSAGES)
        quick_messages = {}
        for cat in ["EMERGENCY", "SIMULACRO", "OPERATIONAL"]:
            msgs = raw_qm.get(cat, DEFAULT_QUICK_MESSAGES.get(cat, [])) if isinstance(raw_qm, dict) else DEFAULT_QUICK_MESSAGES.get(cat, [])
            valid_msgs = []
            if isinstance(msgs, list):
                for m in msgs:
                    if isinstance(m, dict) and "title" in m and "body" in m:
                        target = str(m.get("target", "TODOS")).strip().upper()
                        if target in {"FAMILIAS", "FAMILIA"}:
                            target = "FAMILIA"
                        elif target not in {"TODOS", "ESTUDIANTES", "PERSONAL"}:
                            target = "TODOS"
                        valid_msgs.append({"title": str(m["title"]), "body": str(m["body"]), "target": target})
            if not valid_msgs:
                valid_msgs = list(DEFAULT_QUICK_MESSAGES.get(cat, []))
            elif len(valid_msgs) > 24:
                valid_msgs = valid_msgs[:24]
            quick_messages[cat] = valid_msgs

        return cls(
            fcm_topic_students=str(fcm_topic_students),
            fcm_topic_staff=str(fcm_topic_staff),
            fcm_topic_families=str(fcm_topic_families),
            lan_port_estudiante=int(lan_port_estudiante),
            lan_port_personal=int(lan_port_personal),
            lan_port_familiar=int(lan_port_familiar),
            broadcast_address=str(merged["broadcast_address"]),
            lan_retries=int(merged["lan_retries"]),
            lan_retry_delay_ms=int(merged["lan_retry_delay_ms"]),
            lan_secret_key=str(merged["lan_secret_key"]),
            firebase_credentials_path=str(merged["firebase_credentials_path"]),
            default_event_id=str(merged["default_event_id"]),
            default_title=str(merged["default_title"]),
            default_message=str(merged["default_message"]),
            use_default_title=bool(merged.get("use_default_title", True)),
            enable_lan=bool(merged["enable_lan"]),
            enable_fcm=bool(merged["enable_fcm"]),
            low_resource_mode=bool(merged.get("low_resource_mode", False)),
            api_base_url=api_base_url,
            trigger_auth_token=str(merged.get("trigger_auth_token", "")),
            max_devices_per_user=max(0, int(max_devices_per_user)),
            database_url=str(merged.get("database_url", DEFAULT_CONFIG["database_url"])),
            institution_name=str(merged.get("institution_name", DEFAULT_CONFIG["institution_name"])),
            institution_subtitle=str(merged.get("institution_subtitle", DEFAULT_CONFIG["institution_subtitle"])),
            school_max_years=int(merged.get("school_max_years", DEFAULT_CONFIG["school_max_years"])),
            default_source=str(merged.get("default_source", DEFAULT_CONFIG["default_source"])),
            web_admin_token=str(merged.get("web_admin_token", DEFAULT_CONFIG["web_admin_token"])),
            hosting_base_url=str(merged.get("hosting_base_url", DEFAULT_CONFIG["hosting_base_url"])),
            hosting_api_key=str(merged.get("hosting_api_key", DEFAULT_CONFIG["hosting_api_key"])),
            hosting_sync_interval_seconds=int(merged.get("hosting_sync_interval_seconds", DEFAULT_CONFIG["hosting_sync_interval_seconds"])),
            hosting_sync_enabled=bool(merged.get("hosting_sync_enabled", DEFAULT_CONFIG["hosting_sync_enabled"])),
            hosting_user_status_sync_interval_seconds=int(merged.get("hosting_user_status_sync_interval_seconds", DEFAULT_CONFIG["hosting_user_status_sync_interval_seconds"])),
            hosting_retention_days=int(merged.get("hosting_retention_days", DEFAULT_CONFIG["hosting_retention_days"])),
            last_backup_at=str(merged.get("last_backup_at", "")),
            ram_profile=str(merged.get("ram_profile", "auto")),
            quick_messages=quick_messages,
            version=str(merged.get("version", DEFAULT_CONFIG["version"])),
        )

    def to_dict(self) -> dict:
        return {
            "database_url": self.database_url,
            "fcm_topic": self.fcm_topic_students,
            "fcm_topic_students": self.fcm_topic_students,
            "fcm_topic_staff": self.fcm_topic_staff,
            "fcm_topic_families": self.fcm_topic_families,
            "lan_port": self.lan_port_estudiante,
            "lan_port_estudiante": self.lan_port_estudiante,
            "lan_port_personal": self.lan_port_personal,
            "lan_port_familiar": self.lan_port_familiar,
            "broadcast_address": self.broadcast_address,
            "lan_retries": self.lan_retries,
            "lan_retry_delay_ms": self.lan_retry_delay_ms,
            "lan_secret_key": self.lan_secret_key,
            "firebase_credentials_path": self.firebase_credentials_path,
            "default_event_id": self.default_event_id,
            "default_title": self.default_title,
            "default_message": self.default_message,
            "use_default_title": self.use_default_title,
            "enable_lan": self.enable_lan,
            "enable_fcm": self.enable_fcm,
            "low_resource_mode": self.low_resource_mode,
            "api_base_url": self.api_base_url,
            "trigger_auth_token": self.trigger_auth_token,
            "max_devices_per_user": self.max_devices_per_user,
            "institution_name": self.institution_name,
            "institution_subtitle": self.institution_subtitle,
            "school_max_years": self.school_max_years,
            "version": self.version,
            "default_source": self.default_source,
            "web_admin_token": self.web_admin_token,
            "hosting_base_url": self.hosting_base_url,
            "hosting_api_key": self.hosting_api_key,
            "hosting_sync_interval_seconds": self.hosting_sync_interval_seconds,
            "hosting_sync_enabled": self.hosting_sync_enabled,
            "hosting_user_status_sync_interval_seconds": self.hosting_user_status_sync_interval_seconds,
            "hosting_retention_days": self.hosting_retention_days,
            "last_backup_at": self.last_backup_at,
            "ram_profile": self.ram_profile,
            "carto_api_key": self.carto_api_key,
        }


def load_quick_messages(qm_path: Path, legacy_data: dict | None = None) -> dict[str, list[dict[str, str]]]:
    """Carga los mensajes predefinidos oficiales desde quick_messages.json.
    Si no existe, migra desde config.json o usa DEFAULT_QUICK_MESSAGES.
    Asegura incorporar las plantillas predeterminadas oficiales que falten.
    """
    loaded = None
    if qm_path.exists():
        try:
            raw = json.loads(qm_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and any(cat in raw for cat in ["EMERGENCY", "SIMULACRO", "OPERATIONAL"]):
                loaded = raw
        except Exception:
            pass

    if loaded is None:
        legacy_qm = legacy_data.get("quick_messages") if legacy_data and isinstance(legacy_data, dict) else None
        if isinstance(legacy_qm, dict) and any(cat in legacy_qm for cat in ["EMERGENCY", "SIMULACRO", "OPERATIONAL"]):
            loaded = legacy_qm

    if loaded is None:
        loaded = dict(DEFAULT_QUICK_MESSAGES)

    merged_qm = {}
    for cat in ["EMERGENCY", "SIMULACRO", "OPERATIONAL"]:
        existing = loaded.get(cat, []) if isinstance(loaded, dict) else []
        defaults = DEFAULT_QUICK_MESSAGES.get(cat, [])
        existing_titles = {m.get("title", "").strip().upper() for m in existing if isinstance(m, dict)}

        combined = [dict(m) for m in existing if isinstance(m, dict)]
        for d in defaults:
            if d.get("title", "").strip().upper() not in existing_titles:
                combined.append(dict(d))
                existing_titles.add(d.get("title", "").strip().upper())
        merged_qm[cat] = combined[:24]

    save_quick_messages(qm_path, merged_qm)
    return merged_qm


def save_quick_messages(qm_path: Path, quick_messages: dict) -> None:
    """Guarda los mensajes predefinidos oficiales de forma atómica en quick_messages.json."""
    qm_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = qm_path.with_suffix(".tmp")
    content = json.dumps(quick_messages, indent=2, ensure_ascii=False)
    temp_path.write_text(content, encoding="utf-8")
    os.replace(temp_path, qm_path)


def load_test_quick_messages(test_qm_path: Path) -> dict[str, list[dict[str, str]]]:
    """Carga las plantillas de prueba/ensayo desde test_quick_messages.json."""
    if test_qm_path.exists():
        try:
            raw = json.loads(test_qm_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and any(cat in raw for cat in ["EMERGENCY", "SIMULACRO", "OPERATIONAL"]):
                return raw
        except Exception:
            pass

    save_test_quick_messages(test_qm_path, DEFAULT_TEST_QUICK_MESSAGES)
    return dict(DEFAULT_TEST_QUICK_MESSAGES)


def save_test_quick_messages(test_qm_path: Path, test_quick_messages: dict) -> None:
    """Guarda las plantillas de prueba en test_quick_messages.json."""
    test_qm_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = test_qm_path.with_suffix(".tmp")
    content = json.dumps(test_quick_messages, indent=2, ensure_ascii=False)
    temp_path.write_text(content, encoding="utf-8")
    os.replace(temp_path, test_qm_path)


def load_config(path: str) -> AppConfig:
    config_path = Path(path)
    data = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"{config_path.name} no contiene JSON válido (línea {exc.lineno}, "
                f"columna {exc.colno}). Corrige el archivo y vuelve a iniciar."
            ) from None
        except (OSError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                f"No se pudo leer {config_path.name} ({type(exc).__name__}). "
                "Comprueba permisos y que el archivo use UTF-8."
            ) from None
        if not isinstance(data, dict):
            raise RuntimeError(
                f"{config_path.name} debe contener un objeto JSON. "
                "Restaura una copia válida o vuelve a generarlo desde config.example.json."
            )

    qm_path = config_path.parent / "quick_messages.json"
    data["quick_messages"] = load_quick_messages(qm_path, legacy_data=data)

    # Allow environment overrides without editing files
    env_credentials = os.getenv("SAE_FIREBASE_CREDENTIALS")
    env_topic = os.getenv("SAE_FCM_TOPIC")
    env_topic_students = os.getenv("SAE_FCM_TOPIC_STUDENTS")
    env_topic_staff = os.getenv("SAE_FCM_TOPIC_STAFF")
    env_topic_families = os.getenv("SAE_FCM_TOPIC_FAMILIES")
    env_lan_port = os.getenv("SAE_LAN_PORT")
    env_lan_port_estudiante = os.getenv("SAE_LAN_PORT_ESTUDIANTE")
    env_lan_port_personal = os.getenv("SAE_LAN_PORT_PERSONAL")
    env_lan_port_familiar = os.getenv("SAE_LAN_PORT_FAMILIAR")
    env_broadcast = os.getenv("SAE_BROADCAST_ADDRESS")
    env_api_base_url = os.getenv("SAE_API_BASE_URL")
    env_low_resource_mode = os.getenv("SAE_LOW_RESOURCE_MODE")

    if env_credentials:
        data["firebase_credentials_path"] = env_credentials
    credentials_path = Path(
        str(data.get("firebase_credentials_path", "firebase/serviceAccountKey.json"))
    ).expanduser()
    if not credentials_path.is_absolute():
        credentials_path = config_path.resolve().parent / credentials_path
    data["firebase_credentials_path"] = str(credentials_path)
    if env_topic:
        data["fcm_topic"] = env_topic
    if env_topic_students:
        data["fcm_topic_students"] = env_topic_students
    if env_topic_staff:
        data["fcm_topic_staff"] = env_topic_staff
    if env_topic_families:
        data["fcm_topic_families"] = env_topic_families
    if env_lan_port and env_lan_port.isdigit():
        data["lan_port"] = int(env_lan_port)
    if env_lan_port_estudiante and env_lan_port_estudiante.isdigit():
        data["lan_port_estudiante"] = int(env_lan_port_estudiante)
    if env_lan_port_personal and env_lan_port_personal.isdigit():
        data["lan_port_personal"] = int(env_lan_port_personal)
    if env_lan_port_familiar and env_lan_port_familiar.isdigit():
        data["lan_port_familiar"] = int(env_lan_port_familiar)
    if env_broadcast:
        data["broadcast_address"] = env_broadcast
    if env_api_base_url:
        data["api_base_url"] = env_api_base_url
    if env_low_resource_mode is not None:
        data["low_resource_mode"] = env_low_resource_mode.strip().lower() in {
            "1",
            "true",
            "yes",
            "y",
            "on",
        }

    try:
        cfg = AppConfig.from_dict(data)
        # Auto-reparación atómica: Si faltaban claves en config.json local, re-guardar para autocompletar
        missing_keys = set(DEFAULT_CONFIG.keys()) - set(data.keys())
        if missing_keys and config_path.exists():
            try:
                save_config(cfg, str(config_path))
                logger.info("Auto-completadas %d claves faltantes en %s", len(missing_keys), config_path.name)
            except Exception:
                pass
        return cfg
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError(
            f"{config_path.name} contiene un valor incompatible ({type(exc).__name__}). "
            "Revisa puertos, intervalos y límites numéricos; corrige el archivo y reinicia."
        ) from None


def save_config(config: AppConfig, path: str) -> None:
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = config_path.with_suffix(".tmp")
    content = json.dumps(config.to_dict(), indent=2, ensure_ascii=True)
    temp_path.write_text(content, encoding="utf-8")
    os.replace(temp_path, config_path)

    # Persistir también en quick_messages.json
    qm_path = config_path.parent / "quick_messages.json"
    save_quick_messages(qm_path, config.quick_messages)
