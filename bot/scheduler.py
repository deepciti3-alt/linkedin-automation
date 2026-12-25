"""The heartbeat. Windows runs `main.py tick` every 10 minutes; tick decides if anything is due:
the weekly batch (Saturday evening), reminders, and publishing each day's post at its time."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import core, linkedin, notify, paths, store, timeutil, weekly, writer
from .progress import Progress

log = logging.getLogger("bot.scheduler")
TASK_NAME = "LinkedIn Ghostwriter"
APP_TASK_NAME = "LinkedIn Ghostwriter App"  # same name in appctl.py
WAKE_TASK_NAME = "LinkedIn Ghostwriter Wake"


def _once(state: dict, key: str) -> bool:
    """True the first time a key is seen (avoids repeating the same notification)."""
    seen = state.setdefault("notified", {})
    if key in seen:
        return False
    seen[key] = datetime.now().isoformat(timespec="seconds")
    if len(seen) > 300:
        for k in sorted(seen, key=seen.get)[:100]:
            seen.pop(k, None)
    return True


def token_health(state: dict, today: str) -> None:
    tok = linkedin.load_token()
    if not tok:
        if _once(state, f"no-token-{today}"):
            notify.notify("LinkedIn not connected", "Posting is paused. Run: python main.py auth")
        return
    left = tok.days_left()
    if left is not None and left <= 7 and _once(state, f"token-{today}"):
        if left <= 0:
            notify.notify("LinkedIn login expired", "Posting is paused. Run: python main.py auth (takes 1 minute).")
        else:
            notify.notify("LinkedIn login expires soon", f"{left:.0f} days left. Run: python main.py auth")


def publish_due(cfg: dict, state: dict, now: datetime, dry_run: bool = False) -> list[str]:
    msgs: list[str] = []
    today = now.date().isoformat()
    late = timedelta(minutes=int(cfg["week"].get("max_late_minutes", 240)))
    catchup = timeutil.parse_hhmm(cfg["week"].get("catch_up_until", "21:30"))
    remind = timedelta(hours=float(cfg["approval"].get("remind_hours_before", 3)))
    if core.published_on(today):
        return msgs
    draft = store.draft_for_date(today)
    if not draft:
        return msgs
    # each draft carries its own (slightly varied) time; fall back to the day's base time
    try:
        slot = datetime.fromisoformat(draft.meta.get("scheduled_for", ""))
        if slot.tzinfo is None:
            slot = slot.replace(tzinfo=now.tzinfo)
    except (ValueError, TypeError):
        slot = timeutil.slot_for(now.date(), cfg) or datetime.combine(now.date(), timeutil.time_for_day(now.date(), cfg), tzinfo=now.tzinfo)
    auto = bool(cfg["approval"].get("auto_post_if_no_reply", True))

    # reminder before an unapproved post goes live
    if draft.status == "pending" and slot - remind <= now < slot and _once(state, f"remind-{draft.id}"):
        if auto:
            notify.notify("Today's LinkedIn post isn't approved yet",
                          f"\"{draft.meta.get('topic', '')}\" goes live at {slot:%I:%M %p} automatically. Open the app to approve, edit or reject.")
        else:
            notify.notify("Approve today's LinkedIn post",
                          f"\"{draft.meta.get('topic', '')}\" will only go live at {slot:%I:%M %p} if you approve it.")

    # laptop off/asleep at the slot? post as soon as it is back on, the same day, until catch_up_until
    window_end = max(slot + late, datetime.combine(slot.date(), catchup, tzinfo=slot.tzinfo))
    if slot <= now <= window_end:
        go = draft.status == "approved" or (draft.status == "pending" and auto)
        if go:
            if draft.status == "pending":
                draft.meta["auto_approved"] = True
            try:
                res = core.publish_draft(cfg, draft, dry_run=dry_run, now=now)
                msgs.append(f"Published: {res.get('url')}")
                if not dry_run:
                    late_note = f" (late: the laptop was off or asleep at {slot:%I:%M %p})" if now > slot + timedelta(minutes=20) else ""
                    notify.notify("Posted on LinkedIn" + late_note, f"{draft.meta.get('topic', '')}." + (f" {res.get('note')}" if res.get("note") else ""), open_app=True)
            except core.WeeklyLimit as e:
                core.mark(draft, "skipped", str(e))
                notify.notify("Weekly limit reached", f"\"{draft.meta.get('topic', '')}\" was not posted: {e}")
                msgs.append(str(e))
            except linkedin.UncertainPublish as e:
                core.mark(draft, "check_manually", str(e))
                notify.notify("Check LinkedIn", str(e))
                msgs.append(str(e))
            except (linkedin.LinkedInError, RuntimeError) as e:
                log.error("Publishing failed: %s", e)
                if _once(state, f"pubfail-{today}-{type(e).__name__}"):
                    notify.notify("LinkedIn post failed", str(e)[:250])
                msgs.append(f"Publish failed: {e}")
        elif draft.status == "needs_attention" and _once(state, f"attn-{draft.id}"):
            notify.notify("Today's LinkedIn post needs a fix", "It failed the quality check, so it won't post by itself. Open the app to edit or regenerate it.")
    elif now > window_end and draft.status in ("pending", "approved", "needs_attention"):
        topic = draft.meta.get("topic", "")
        when = core.rescue_missed(cfg, draft, now) if draft.status != "needs_attention" else None
        if when:
            notify.notify("Today's post moved", f"\"{topic}\" couldn't go out at {slot:%I:%M %p} (laptop off or asleep). New time: {when}.")
            msgs.append(f"Missed its time - moved to {when}.")
        else:
            core.mark(draft, "missed", "Posting window closed (PC off, not approved, or an error).")
            if _once(state, f"missed-{draft.id}"):
                notify.notify("Today's post was not published", f"\"{topic}\" missed its time and there was no free slot to move it to.")
            msgs.append("Posting window closed - today's draft marked missed.")
    return msgs


def weekly_due(cfg: dict, state: dict, now: datetime) -> datetime | None:
    """The batch moment that is due now (this week's, or last week's if the PC was off), else None."""
    bt = timeutil.batch_time(cfg, now)
    last_bt = bt if now >= bt else timeutil.batch_time(cfg, now - timedelta(days=7))
    key = timeutil.iso_week(last_bt)
    if "week_done" not in state:
        # first run after install: start with the NEXT batch (use "Generate next week" for this one)
        state["week_done"] = key
        return None
    if state.get("week_done") == key:
        return None
    last_try = state.get("week_last_try", "")
    try:
        if last_try and now - datetime.fromisoformat(last_try) < timedelta(hours=3):
            return None
    except ValueError:
        pass
    return last_bt


def tick(cfg: dict, now: datetime | None = None, dry_run: bool = False) -> str:
    now = now or timeutil.now(cfg)
    with store.RunLock() as lock:
        if not lock.acquired:
            return "Another job is running - skipping."
        state = store.load_state()
        today = now.date().isoformat()
        msgs: list[str] = []
        try:
            for m in core.stale_cleanup(cfg):
                msgs.append(m)
                notify.notify("A post was moved", m)
            token_health(state, today)
            msgs += publish_due(cfg, state, now, dry_run=dry_run)

            due = weekly_due(cfg, state, now)
            if due:
                state["week_last_try"] = now.isoformat(timespec="seconds")
                store.save_state({**store.load_state(), "week_last_try": state["week_last_try"]})
                prog = Progress("week", "Weekly batch")
                try:
                    msgs.append(weekly.run_week(cfg, start=now, progress=prog))
                    state["week_done"] = timeutil.iso_week(due)
                except writer.WriterError as e:
                    prog.done(False, f"Weekly batch failed: {e}")
                    log.error("Weekly batch failed: %s", e)
                    if _once(state, f"weekfail-{today}"):
                        notify.notify("Weekly LinkedIn batch failed", f"{str(e)[:200]} Will retry in 3 hours, or use 'Generate week' in the app.")
                    msgs.append(f"Weekly batch failed: {e}")

            if state.get("tracker_synced") != today:
                n = store.sync_tracker()
                state["tracker_synced"] = today
                if n:
                    msgs.append(f"Imported numbers for {n} post(s) from posts_tracker.csv.")
        finally:
            fresh = store.load_state()  # keep keys other steps saved (pillar weights, API version, week_done)
            for k, v in state.items():
                if k not in ("pillar_weights", "linkedin_version_ok", "last_week_run"):
                    fresh[k] = v
            fresh["last_tick"] = now.isoformat(timespec="seconds")
            store.save_state(fresh)
        return " ".join(msgs) or "Nothing due."


# ---------------------------------------------------------------- Windows: automation + start at login

INSTALL_VERSION = 3  # bump when the tasks below change; the next check re-installs them by itself
_task_cache: dict = {"t": 0.0, "data": None}


def _pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def _ps(script: str, timeout: int = 90) -> subprocess.CompletedProcess:
    import base64
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=0x08000000)


def make_icon() -> Path | None:
    """A small app icon for the desktop shortcut (made once with Pillow)."""
    ico = paths.ROOT / "bot" / "assets" / "app.ico"
    if ico.exists():
        return ico
    try:
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((8, 8, 248, 248), radius=56, fill=(31, 41, 55, 255))
        d.rectangle((40, 206, 216, 222), fill=(234, 88, 12, 255))
        try:
            f = ImageFont.truetype(str(paths.FONTS / "Poppins-ExtraBold.ttf"), 150)
        except OSError:
            f = ImageFont.load_default()
        d.text((128, 112), "G", font=f, fill=(255, 255, 255, 255), anchor="mm")
        ico.parent.mkdir(parents=True, exist_ok=True)
        img.save(ico, sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])
        return ico
    except Exception as e:  # noqa: BLE001 - the shortcut works without an icon
        log.debug("icon: %s", e)
        return None


def install_windows_task(start_app: bool = True, autostart: bool = True) -> str:
    """Turn on automation:
    1) 'LinkedIn Ghostwriter'      - every 10 minutes: posts what is due, runs the weekly batch, restarts the app if needed
    2) 'LinkedIn Ghostwriter App'  - starts the app quietly when you log in (works on battery, restarts if it crashes)
    3) a 'LinkedIn Ghostwriter' shortcut on your desktop to open the app
    """
    if os.name != "nt":
        line = f"*/10 * * * * cd '{paths.ROOT}' && '{sys.executable}' main.py tick >> logs/cron.log 2>&1"
        return "Not on Windows. Add this line with `crontab -e` instead:\n" + line
    main = paths.ROOT / "main.py"
    root = str(paths.ROOT).replace("'", "''")
    py = _pythonw().replace("'", "''")
    mainq = str(main).replace("'", "''")
    icon = make_icon()
    iconq = (str(icon) if icon else "").replace("'", "''")
    ps = f"""
$ErrorActionPreference = 'Stop'
$py = '{py}'
$root = '{root}'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 90)

# 1) the heartbeat: every 10 minutes, all day
$action = New-ScheduledTaskAction -Execute $py -Argument '"{mainq}" tick' -WorkingDirectory $root
$daily = New-ScheduledTaskTrigger -Daily -At '00:00'
$daily.Repetition = (New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Minutes 10) -RepetitionDuration (New-TimeSpan -Hours 23 -Minutes 59)).Repetition
Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $action -Trigger $daily -Settings $settings -Description 'Publishes LinkedIn posts on time, writes the weekly batch and keeps the app running. Folder: {root}' -Force | Out-Null
Write-Output 'TICK_OK'

$sh = New-Object -ComObject WScript.Shell
$startupLnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'LinkedIn Ghostwriter.lnk'

# 2) the app: starts quietly when you log in
if ({'$true' if autostart else '$false'}) {{
  $appOk = $false
  try {{
    $appSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
    $appAction = New-ScheduledTaskAction -Execute $py -Argument '"{mainq}" app --startup' -WorkingDirectory $root
    $logon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\\$env:USERNAME"
    $logon.Delay = 'PT20S'
    Register-ScheduledTask -TaskName '{APP_TASK_NAME}' -Action $appAction -Trigger $logon -Settings $appSettings -Description 'LinkedIn Ghostwriter app (http://localhost) - starts when you log in' -Force | Out-Null
    $appOk = $true
    if (Test-Path $startupLnk) {{ Remove-Item $startupLnk -Force }}
    Write-Output 'APPTASK_OK'
  }} catch {{
    Write-Output 'APPTASK_SKIPPED'
  }}
  if (-not $appOk) {{
    # no permission for a login task: use the Startup folder instead (always allowed)
    $l = $sh.CreateShortcut($startupLnk); $l.TargetPath = $py; $l.Arguments = '"{mainq}" app --startup'; $l.WorkingDirectory = $root; $l.WindowStyle = 7; $l.Save()
    Write-Output 'STARTUP_LINK'
  }}
}}

# 3) desktop shortcut to open the app
try {{
  $desk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'LinkedIn Ghostwriter.lnk'
  $d = $sh.CreateShortcut($desk); $d.TargetPath = $py; $d.Arguments = '"{mainq}" open'; $d.WorkingDirectory = $root
  $d.Description = 'Open the LinkedIn Ghostwriter app'
  if ('{iconq}') {{ $d.IconLocation = '{iconq},0' }}
  $d.Save()
  Write-Output 'DESKTOP_OK'
}} catch {{ Write-Output 'DESKTOP_SKIPPED' }}
Write-Output 'OK'
"""
    paths.SCRIPTS.mkdir(parents=True, exist_ok=True)
    (paths.SCRIPTS / "install_task.ps1").write_text(ps, encoding="utf-8-sig")  # kept for reference
    p = _ps(ps)
    _task_cache["t"] = 0
    if p.returncode != 0 or "TICK_OK" not in p.stdout:
        raise RuntimeError("Could not create the scheduled task:\n" + (p.stderr or p.stdout)[-1500:])
    msg = f"Automation on: '{TASK_NAME}' checks every 10 minutes (on battery too)."
    if autostart:
        if "APPTASK_OK" in p.stdout or "STARTUP_LINK" in p.stdout:
            msg += " The app now starts by itself when you log in."
        else:
            msg += " (The app could not be set to start at login.)"
    if "DESKTOP_OK" in p.stdout:
        msg += " A 'LinkedIn Ghostwriter' shortcut is on your desktop."
    if start_app and autostart:
        from . import appctl
        try:
            port = appctl.port_of({"app": {}})
            info = appctl.ping(port)
            if info is None or info.get("old"):
                if info:
                    appctl.stop_old_copies(port)
                appctl.start_background(quiet=True, port=port)
        except Exception as e:  # noqa: BLE001
            log.warning("Could not start the app now: %s", e)
    try:
        install_wake_task(__import__("bot.config", fromlist=["load_config"]).load_config())
    except Exception as e:  # noqa: BLE001 - wake setup must not disable automation
        log.warning("Could not install wake task: %s", e)
    return msg


def install_wake_task(cfg: dict) -> str:
    """Register one wake-capable tick trigger for each selected posting weekday."""
    if os.name != "nt":
        return "Wake task is only available on Windows."
    root = str(paths.ROOT).replace("'", "''")
    py = _pythonw().replace("'", "''")
    mainq = str(paths.ROOT / "main.py").replace("'", "''")
    triggers = []
    for day in timeutil.post_days(cfg):
        base = timeutil.parse_hhmm(cfg["week"].get("post_times", {}).get(day, "10:00"))
        wake = (datetime.combine(datetime.today().date(), base) - timedelta(minutes=3)).time()
        full_day = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}.get(day, "Monday")
        triggers.append(f"(New-ScheduledTaskTrigger -Weekly -DaysOfWeek {full_day} -At '{wake:%H:%M}')")
    if not triggers:
        return "No posting days are selected."
    ps = f"""
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute '{py}' -Argument '\"{mainq}\" tick' -WorkingDirectory '{root}'
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 90)
$triggers = @({', '.join(triggers)})
Register-ScheduledTask -TaskName '{WAKE_TASK_NAME}' -Action $action -Trigger $triggers -Settings $settings -Description 'Wakes the PC shortly before LinkedIn posting times.' -Force | Out-Null
Write-Output 'OK'
"""
    p = _ps(ps)
    _task_cache["t"] = 0
    if p.returncode != 0 or "OK" not in p.stdout:
        raise RuntimeError((p.stderr or p.stdout)[-1200:])
    return "Wake task updated."


def remove_app_autostart() -> str:
    if os.name != "nt":
        return "Not on Windows."
    p = _ps(f"""
Unregister-ScheduledTask -TaskName '{APP_TASK_NAME}' -Confirm:$false -ErrorAction SilentlyContinue
$l = Join-Path ([Environment]::GetFolderPath('Startup')) 'LinkedIn Ghostwriter.lnk'
if (Test-Path $l) {{ Remove-Item $l -Force }}
Write-Output 'OK'
""")
    _task_cache["t"] = 0
    return "The app will no longer start by itself at login. (Posting still runs every 10 minutes.)" if "OK" in p.stdout \
        else "Could not change it: " + (p.stderr or p.stdout)[-300:]


def remove_windows_task() -> str:
    if os.name != "nt":
        return "Not on Windows - remove the line from `crontab -e`."
    out = []
    for name in (TASK_NAME, APP_TASK_NAME, WAKE_TASK_NAME):
        p = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                            f"Unregister-ScheduledTask -TaskName '{name}' -Confirm:$false"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=0x08000000)
        out.append(f"{name}: {'removed' if p.returncode == 0 else 'not found'}")
    remove_app_autostart()
    return "; ".join(out)


def task_info(max_age: float = 300) -> dict:
    """{"tick": "Ready"|"Running"|"NOT INSTALLED", "app": ..., "startup_link": bool} (cached for 5 minutes)."""
    import json
    import time
    if os.name != "nt":
        return {"tick": "not Windows", "app": "not Windows", "startup_link": False}
    if _task_cache["data"] and time.time() - _task_cache["t"] < max_age:
        return _task_cache["data"]
    try:
        p = _ps(f"""
$r = @{{}}
$t = Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue
$r.tick = if ($t) {{ "$($t.State)" }} else {{ 'NOT INSTALLED' }}
$a = Get-ScheduledTask -TaskName '{APP_TASK_NAME}' -ErrorAction SilentlyContinue
$r.app = if ($a) {{ "$($a.State)" }} else {{ 'NOT INSTALLED' }}
$w = Get-ScheduledTask -TaskName '{WAKE_TASK_NAME}' -ErrorAction SilentlyContinue
$r.wake = if ($w) {{ "$($w.State)" }} else {{ 'NOT INSTALLED' }}
$r.app_args = if ($a) {{ "$($a.Actions[0].Arguments)" }} else {{ '' }}
$r.startup_link = Test-Path (Join-Path ([Environment]::GetFolderPath('Startup')) 'LinkedIn Ghostwriter.lnk')
$r | ConvertTo-Json -Compress
""", timeout=40)
        data = json.loads((p.stdout or "{}").strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001
        log.debug("task_info: %s", e)
        data = {"tick": "unknown", "app": "unknown", "startup_link": False}
    _task_cache.update(t=time.time(), data=data)
    return data


def autostart_on() -> bool:
    i = task_info()
    return i.get("app") not in ("NOT INSTALLED", "unknown", "not Windows", None) or bool(i.get("startup_link"))


def windows_task_status() -> str:
    if os.name != "nt":
        return "not Windows"
    i = task_info()
    return i.get("tick", "unknown") if i.get("tick") == "NOT INSTALLED" else f"{i.get('tick')}"


def upgrade_install(cfg: dict) -> str | None:
    """After an update: re-create the Windows tasks once with the new settings (no clicks needed)."""
    if os.name != "nt":
        return None
    st = store.load_state()
    if st.get("install_version") == INSTALL_VERSION:
        return None
    if task_info(max_age=0).get("tick") == "NOT INSTALLED":
        moved = core.fix_schedule(cfg)
        store.save_state({**store.load_state(), "install_version": INSTALL_VERSION})
        return "Queue repaired: " + "; ".join(moved) if moved else None
    store.save_state({**store.load_state(), "install_version": INSTALL_VERSION})  # first: never loop on a failure
    msg = install_windows_task(start_app=False, autostart=bool(cfg["app"].get("autostart", True)))
    try:
        moved = core.fix_schedule(cfg)
        if moved:
            msg += " Queue repaired: " + "; ".join(moved[:5])
    except Exception as e:  # noqa: BLE001 - task upgrade still completes
        log.warning("Could not repair the queue during install upgrade: %s", e)
    log.info("Updated the Windows automation: %s", msg)
    return msg
