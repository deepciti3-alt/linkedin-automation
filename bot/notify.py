"""Desktop notifications (Windows toast; clicking it opens the app) + a plain log you can always read."""
from __future__ import annotations

import base64
import logging
import os
import subprocess
from datetime import datetime
from xml.sax.saxutils import escape

from . import paths

log = logging.getLogger("bot.notify")
_PS_APPID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
APP_URL = "http://127.0.0.1:8787/"


def set_app_url(port: int) -> None:
    global APP_URL
    APP_URL = f"http://127.0.0.1:{port}/"


def notify(title: str, message: str, open_app: bool = True) -> None:
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    with open(paths.NOTIFY_LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M}  {title}: {message}\n")
    log.info("NOTIFY %s: %s", title, message)
    if os.name != "nt" or os.environ.get("LI_BOT_NO_TOAST"):
        return
    launch = f' activationType="protocol" launch="{escape(APP_URL)}"' if open_app else ""
    actions = (f'<actions><action content="Open the app" activationType="protocol" arguments="{escape(APP_URL)}"/></actions>'
               if open_app else "")
    xml = (f"<toast{launch}><visual><binding template=\"ToastGeneric\"><text>{escape(title[:120])}</text>"
           f"<text>{escape(message[:400])}</text></binding></visual>{actions}</toast>")
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null\n"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null\n"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        f"$x.LoadXml('{xml.replace(chr(39), chr(39) * 2)}')\n"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{_PS_APPID}').Show([Windows.UI.Notifications.ToastNotification]::new($x))\n"
    )
    try:
        enc = base64.b64encode(script.encode("utf-16-le")).decode()
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", enc],
                       capture_output=True, timeout=30, creationflags=0x08000000)
    except Exception as e:  # noqa: BLE001 - notifications are best effort
        log.debug("toast failed: %s", e)
