# DESIGN SYSTEM — SISTEMA ÁNGEL GUARDIÁN

**Versión:** 1.1  
**Estado:** Estándar institucional consolidado  
**Plataforma:** Python + Tkinter/ttk  
**Aplicaciones:** Servidor Central y Programa Activador  
**Identidad:** Sistema Ángel Guardián

---

# 1. FILOSOFÍA DE DISEÑO

Ángel Guardián es un ecosistema de aplicaciones institucionales destinadas a la gestión de alertas escolares, operaciones, identidades y credenciales.

Todas las aplicaciones deben transmitir:

- Profesionalismo.
- Seguridad.
- Claridad.
- Confianza.
- Precisión.
- Coherencia institucional.
- Facilidad de uso.

La regla principal es:

**Una misma familia de software, diferentes herramientas, una identidad visual común.**

Ninguna aplicación debe parecer un producto independiente del ecosistema.

# 2. IDENTIDAD INSTITUCIONAL

Nombre principal: SISTEMA ÁNGEL GUARDIÁN.

Las aplicaciones deben mostrar su nombre funcional y mantener visible su pertenencia al ecosistema.

Nombres oficiales:

- Ángel Guardián | Servidor Central.
- Ángel Guardián | Programa Activador.

El símbolo institucional, cuando exista un logotipo oficial, debe utilizarse de forma consistente.

No crear logotipos alternativos ni deformar los recursos institucionales.

# 3. PALETA CROMÁTICA INSTITUCIONAL

## Colores compartidos

| Token | Valor | Uso |
|---|---|---|
| Brand Blue | #2563EB | Identidad institucional |
| Brand Blue Light | #60A5FA | Acentos y elementos destacados |
| Brand Orange | #EA8A32 | Acento funcional |
| Success | #16A34A | Éxito |
| Warning | #D97706 | Advertencias |
| Danger | #DC2626 | Errores y acciones destructivas |
| Info | #0EA5E9 | Información |
| Neutral | #64748B | Estados neutros |

Los colores semánticos deben conservar el mismo significado en ambas aplicaciones.

## Tema del Servidor Central

| Token | Valor |
|---|---|
| Background | #0B1220 |
| Surface | #101C30 |
| Surface Elevated | #17263B |
| Surface Hover | #20334D |
| Border | #2B3B52 |
| Text Primary | #F1F5F9 |
| Text Secondary | #A9B8CC |
| Accent | #3B82F6 |

Personalidad: tecnológica, operativa, sobria y profesional.

## Tema del Programa Activador

| Token | Valor |
|---|---|
| Background | #F5F7FA |
| Surface | #FFFFFF |
| Surface Elevated | #FFFFFF |
| Surface Hover | #F1F5F9 |
| Border | #E2E8F0 |
| Text Primary | #172B45 |
| Text Secondary | #64748B |
| Accent | #EA8A32 |

Personalidad: clara, amigable, minimalista y precisa.

Los dos temas deben conservar una identidad compartida a pesar de utilizar superficies diferentes.

# 4. TIPOGRAFÍA

Utilizar una misma familia tipográfica en ambos programas.

Prioridad:
1. Segoe UI.
2. Aptos.
3. Arial como alternativa compatible.

Escala tipográfica:

| Elemento | Tamaño orientativo |
|---|---:|
| Token | Tamaño | Uso |
|---|---:|---|
| Display | 20 pt | Título principal |
| Title | 14 pt | Tarjetas y encabezados |
| Section | 12 pt | Títulos de sección |
| Body | 10 pt | Texto y controles |
| Small | 9 pt | Etiquetas y metadatos |

Ambos temas utilizan la misma lista de familias candidatas (Segoe UI, Aptos, Arial, Inter, Noto Sans y DejaVu Sans) y la misma escala. La familia concreta se selecciona entre las disponibles en el sistema operativo; no se instala ni se empaqueta ninguna fuente.

Mantener pesos tipográficos consistentes.

No utilizar demasiados tamaños ni mezclar familias tipográficas sin justificación.

Priorizar la legibilidad.

# 5. ESPACIADO Y DIMENSIONES

Utilizar una escala común basada en múltiplos de 4:

- 4 px: separación mínima.
- 8 px: separación compacta.
- 12 px: separación entre elementos.
- 16 px: espaciado estándar.
- 20 px: separación de bloques.
- 24 px: separación entre secciones.
- 32 px: separación amplia.

Los márgenes y paddings deben mantener proporciones similares en ambas aplicaciones.

Evitar interfaces saturadas y espacios desperdiciados.

# 6. BORDES Y SUPERFICIES

Estándares:

- Bordes sutiles.
- Grosor habitual de 1 px.
- Radios de referencia de 6, 8 y 10 px cuando el componente lo permita. Los widgets ttk nativos mantienen las limitaciones de forma del tema `clam`; no se reemplazan por controles personalizados para simular radios.
- Separación clara entre superficies.
- Sombras discretas únicamente cuando sean técnicamente viables.

No utilizar bordes gruesos innecesarios.

No abusar de tarjetas dentro de tarjetas.

# 7. ICONOGRAFÍA

La iconografía debe utilizar una única familia visual profesional.

Características:

- Estilo lineal.
- Grosor consistente.
- Proporciones homogéneas.
- Trazos limpios.
- Tamaños normalizados.
- Buena legibilidad.

Tamaños de referencia:
- 14 px: acciones pequeñas.
- 16 px: controles habituales.
- 20 px: navegación y botones destacados.
- 24 px: acciones principales.

Prohibido utilizar emojis como iconos de interfaz.

Prohibido sustituir iconos mediante caracteres Unicode decorativos.

Priorizar recursos existentes. Si no hay una biblioteca disponible, utilizar recursos gráficos locales o iconos vectoriales dibujados con Canvas de Tkinter.

No introducir nuevas dependencias únicamente para iconografía.

Un mismo concepto debe utilizar el mismo icono en ambas aplicaciones. Las dos implementaciones locales de `icons.py` comparten los mismos trazos Canvas y los mismos nombres para conceptos comunes; `set_icon_color` cambia el color según el tipo de elemento Canvas para mantener el estado activo/inactivo sin errores de configuración.

La familia se dibuja con líneas y formas vectoriales de Canvas (trazo redondeado y tamaños normalizados). No se encontraron ni se reutilizaron recursos gráficos externos adecuados y no se agregaron dependencias.

# 8. BOTONES

Definir cinco variantes:

**Primary:** acción principal de la pantalla (`Accent.TButton`).

**Secondary:** acción alternativa (`Ghost.TButton`).

**Tertiary:** acción de baja prioridad (`Tertiary.TButton`).

**Danger:** acciones destructivas o críticas (`Danger.TButton`).

**Icon Button:** acciones compactas representadas mediante iconos.

Todos deben compartir:

- Altura visual consistente.
- Padding equilibrado.
- Tipografía.
- Alineación.
- Estados hover.
- Estado focus.
- Estado disabled.

Las acciones principales deben ser evidentes.

No presentar acciones destructivas con el mismo tratamiento que acciones ordinarias.

# 9. FORMULARIOS

Todos los formularios deben seguir la misma estructura:

1. Etiqueta clara.
2. Campo de entrada.
3. Ayuda contextual cuando sea necesaria.
4. Validación.
5. Mensaje de error si corresponde.

Establecer estándares para:

- Entry.
- Combobox.
- Checkbutton.
- Radiobutton.
- Text.
- Date y time controls.
- Selectores.
- Campos obligatorios.
- Campos opcionales.

Los formularios deben utilizar una distribución consistente y evitar alineaciones improvisadas.

# 10. TABLAS

Ambas implementaciones ttk utilizan encabezados pequeños en negrita, filas de 34 px, selección con el acento del tema, fondos de fila de superficie y paddings compactos. Las tablas deben compartir además:

- Encabezados claros.
- Filas con altura consistente.
- Selección visible.
- Separadores sutiles.
- Alineación correcta.
- Estados mediante etiquetas.
- Acciones contextualizadas.

No utilizar colores intensos en todas las filas.

La información debe poder escanearse rápidamente.

# 11. ESTADOS SEMÁNTICOS

Utilizar los mismos significados en las dos aplicaciones:

- Verde: operación exitosa o estado correcto.
- Amarillo/ámbar: advertencia o atención.
- Rojo: error, fallo o acción crítica.
- Azul: información o acción institucional.
- Gris: inactivo, desconocido o sin información.

No confundir estados desconocidos con estados correctos.

Acompañar los colores con texto o iconos cuando sea necesario.

# 12. DIÁLOGOS Y NOTIFICACIONES

Unificar el estilo y comportamiento de:

- Confirmaciones.
- Advertencias.
- Errores.
- Información.
- Éxito.
- Ventanas auxiliares.

Los diálogos deben presentar:

- Título claro.
- Mensaje conciso.
- Acción principal.
- Acción secundaria cuando corresponda.

Los botones aceptar y cancelar deben mantener un orden coherente.

Los `messagebox` existentes son diálogos nativos del sistema operativo y no admiten el tema ttk de forma consistente. Se conservan para no cambiar el flujo ni el comportamiento de operaciones; los diálogos Tk/ttk propios usan la tipografía y los componentes temáticos.

# 13. NAVEGACIÓN

Ambas aplicaciones deben compartir criterios de navegación:

- Iconos reconocibles.
- Etiquetas claras.
- Estados activos evidentes.
- Agrupación lógica.
- Jerarquía consistente.
- Tooltips para controles no evidentes.

El Servidor Central puede utilizar una navegación lateral orientada a operaciones.

El Activador puede utilizar una navegación más sencilla orientada al flujo de identificación y credenciales.

La estructura puede ser diferente, pero el lenguaje visual debe ser el mismo.

# 14. ESTÁNDARES FUNCIONALES COMPARTIDOS

La identidad común no se limita a la estética.

También deben compartir convenciones para:

- Formato de fechas y horas.
- Formato de mensajes.
- Terminología.
- Estados.
- Validaciones.
- Búsquedas.
- Presentación de resultados.
- Confirmaciones.
- Mensajes de error.
- Estados vacíos.
- Indicadores de carga.

Un operador debe reconocer los mismos patrones de interacción en las dos aplicaciones.

Las fechas y horas presentadas en ambas interfaces utilizan `dd/mm/aaaa HH:MM` en hora local. Los valores almacenados, las fechas enviadas a servicios y los contratos de datos no se alteran.

# 15. ACCESIBILIDAD Y USABILIDAD

Garantizar:

- Contraste suficiente.
- Tipografía legible.
- Tamaños de controles adecuados.
- Navegación mediante teclado cuando sea posible.
- Focus visible.
- Etiquetas comprensibles.
- Información no dependiente exclusivamente del color.
- Mensajes claros para usuarios no técnicos.

# 16. ARQUITECTURA DEL SISTEMA DE DISEÑO

Mantener una especificación institucional común.

Cuando los proyectos sean independientes, cada uno puede implementar localmente los mismos tokens y componentes.

No introducir dependencias externas innecesarias.

Evitar duplicaciones conceptuales y diferencias accidentales.

Toda modificación futura de una interfaz debe respetar este documento.

# 17. REGLAS DE EVOLUCIÓN

Cualquier nueva pantalla, módulo o aplicación del ecosistema debe:

1. Respetar la identidad institucional.
2. Utilizar los tokens oficiales.
3. Utilizar la iconografía aprobada.
4. Respetar los patrones de interacción.
5. Mantener la escala tipográfica.
6. Utilizar los componentes estandarizados.
7. Conservar la semántica de estados.
8. Evitar estilos aislados sin justificación.

Las excepciones deben estar justificadas por necesidades funcionales.

# 18. AUDITORÍA COMPARATIVA Y ALCANCE IMPLEMENTADO

Se armonizaron tipografía y escala, colores semánticos, dimensiones de botones y tablas, iconografía Canvas común, jerarquía institucional de encabezados y representación de fecha/hora. El Servidor conserva su acento azul y carácter de centro de operaciones; el Activador conserva el tema claro y acento naranja enfocado en credenciales.

Las estructuras de navegación siguen siendo distintas por función. Los diálogos nativos de sistema también conservan su apariencia propia. Los bordes redondeados no se fuerzan donde Tk/ttk no permite aplicarlos de forma nativa.

En la auditoría de tamaños, el Servidor conserva su mínimo funcional de 580 × 520 px y reacomoda formularios, herramientas, tarjetas y barras según el ancho, con scroll vertical en las vistas extensas. El Activador puede reducirse a 800 × 600 px: su espacio de activación pasa a una columna y sus pantallas extensas tienen scroll. El diálogo de edición mantiene la acción principal fija y desplaza el formulario; el gestor de dispositivos ofrece scroll vertical y horizontal para la tabla. El mapa táctico y el editor mantienen breakpoints propios para móviles y tabletas, sin reducir el espacio cartográfico en escritorio.

La validación de esta fase incluye inspección estática de vistas y diálogos, revisión de breakpoints y geometría, sintaxis Python, coherencia entre mapas de iconos, geometría/recoloración Canvas con mock, formato de fecha y `git diff --check`. No se inició ninguna aplicación ni se capturaron pantallas; la apariencia efectiva en distintos escritorios y escalas DPI queda pendiente de prueba visual local. No se conectaron servicios, dispositivos ni redes, ni se ejecutaron operaciones de activación o despacho.

# 19. PRINCIPIO FINAL

Ángel Guardián no debe parecer un conjunto de aplicaciones independientes.

Debe percibirse como una plataforma institucional integrada.

El Servidor Central y el Programa Activador tienen funciones diferentes, pero comparten una misma identidad, lenguaje visual, calidad de interacción y estándares de producto.

**Una identidad. Un estándar. Diferentes herramientas. Un solo ecosistema.**