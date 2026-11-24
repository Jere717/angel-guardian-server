from __future__ import annotations

import logging
import sys
import tkinter as tk
from collections.abc import Callable

from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

pystray = None
if sys.platform == "win32":
    try:
        import pystray
    except Exception:
        logger.warning("No se pudo importar pystray; la bandeja no estará disponible.", exc_info=True)
        pystray = None


class SystemTray:
    def __init__(
        self,
        root: tk.Tk,
        *,
        on_open: Callable[[], None],
        on_compose_alert: Callable[[], None],
        on_open_map: Callable[[], None] | None = None,
        on_open_readings: Callable[[], None] | None = None,
        on_exit: Callable[[], None],
    ) -> None:
        self.root = root
        self._icon: pystray.Icon | None = None
        self._ready = False
        if sys.platform != "win32" or pystray is None:
            logger.info("La bandeja está habilitada solo en Windows 10/11.")
            return

        menu_items = [
            pystray.MenuItem("🖥️ Abrir Centro de Operaciones", self._dispatch(on_open), default=True),
            pystray.MenuItem("🚨 Redactar Alerta...", self._dispatch(on_compose_alert)),
        ]
        if on_open_map:
            menu_items.append(pystray.MenuItem("🌐 Abrir Mapa Táctico...", self._dispatch(on_open_map)))
        if on_open_readings:
            menu_items.append(pystray.MenuItem("📊 Ver Auditoría de Evacuación...", self._dispatch(on_open_readings)))

        menu_items.append(pystray.Menu.SEPARATOR)
        menu_items.append(pystray.MenuItem("🚪 Cerrar Servidor y Salir", self._dispatch(on_exit)))

        menu = pystray.Menu(*menu_items)
        try:
            self._icon = pystray.Icon(
                "angel_guardian_server",
                self._create_image(),
                "Ángel Guardián · Servidor",
                menu,
            )
            self._icon.run_detached(setup=self._mark_ready)
        except Exception:
            logger.warning(
                "No se pudo iniciar el icono de bandeja; la ventana seguirá disponible.",
                exc_info=True,
            )
            self._icon = None

    @property
    def available(self) -> bool:
        return self._icon is not None and self._ready

    def show_notification(self, title: str, message: str) -> None:
        if self._icon and self._ready:
            try:
                self._icon.notify(message, title)
            except Exception as e:
                logger.warning("No se pudo mostrar la notificación de bandeja: %s", e)

    def stop(self) -> None:
        icon, self._icon = self._icon, None
        self._ready = False
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                logger.warning("No se pudo detener correctamente el icono de bandeja.", exc_info=True)

    def _mark_ready(self, icon: pystray.Icon) -> None:
        try:
            icon.visible = True
        except Exception:
            logger.warning("No se pudo hacer visible el icono de bandeja.", exc_info=True)
            return
        self._ready = True

    def _dispatch(self, callback: Callable[[], None]) -> Callable[..., None]:
        def dispatch(_icon: object, _item: object) -> None:
            try:
                self.root.after(0, callback)
            except (tk.TclError, RuntimeError):
                logger.debug("Se ignoró una acción de bandeja durante el cierre.")

        return dispatch

    @staticmethod
    def _create_image() -> Image.Image:
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((4, 4, 60, 60), radius=14, fill="#172554")
        draw.rectangle((30, 13, 34, 39), fill="#F8FAFC")
        draw.ellipse((27, 44, 37, 54), fill="#F87171")
        return image
