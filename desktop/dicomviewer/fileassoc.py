"""Per-user Windows file association for .dcm (HKCU only, no admin rights needed).

Windows 10/11 do not let an app make itself the default handler: the choice is
protected by a hashed UserChoice key. So we register as a candidate (ProgID,
OpenWithProgids, RegisteredApplications) and send the user to the Settings page
where one click makes it the default.
"""
import os
import subprocess
import sys

PROGID = "DicomViewerCustom.dcm"
APP_NAME = "DICOM Viewer"
APP_EXE = "DicomViewer.exe"
CAPS_KEY = r"Software\DicomViewerCustom\Capabilities"
REG_APP_NAME = "DicomViewerCustom"
EXTENSIONS = (".dcm", ".dicom")


def supported():
    return sys.platform == "win32"


def _command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" "%1"', f'"{sys.executable}",0'
    # Dev run: pythonw avoids a console window.
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(exe):
        exe = sys.executable
    run = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "run.py"))
    return f'"{exe}" "{run}" "%1"', f'"{exe}",0'


def _set(root, path, name, value, kind=None):
    import winreg
    with winreg.CreateKeyEx(root, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, kind if kind is not None else winreg.REG_SZ, value)


def _get(root, path, name=""):
    import winreg
    try:
        with winreg.OpenKey(root, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _delete_tree(root, path):
    import winreg
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_tree(root, f"{path}\\{sub}")
        winreg.DeleteKey(root, path)
    except OSError:
        pass


def _notify_shell():
    import ctypes
    SHCNE_ASSOCCHANGED, SHCNF_IDLIST = 0x08000000, 0
    ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)


def is_registered():
    if not supported():
        return False
    import winreg
    return _get(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROGID}\shell\open\command") is not None


def register():
    import winreg
    hk = winreg.HKEY_CURRENT_USER
    cmd, icon = _command()
    base = rf"Software\Classes\{PROGID}"
    _set(hk, base, "", "DICOM file")
    _set(hk, base, "FriendlyTypeName", "DICOM file")
    _set(hk, base + r"\DefaultIcon", "", icon)
    _set(hk, base + r"\shell\open", "FriendlyAppName", APP_NAME)
    _set(hk, base + r"\shell\open\command", "", cmd)
    for ext in EXTENSIONS:
        _set(hk, rf"Software\Classes\{ext}\OpenWithProgids", PROGID, b"", winreg.REG_NONE)
        # Only claims the extension when no other handler is set; an existing choice stays the user's.
        if not _get(hk, rf"Software\Classes\{ext}"):
            _set(hk, rf"Software\Classes\{ext}", "", PROGID)
    app = rf"Software\Classes\Applications\{APP_EXE}"
    _set(hk, app, "FriendlyAppName", APP_NAME)
    _set(hk, app + r"\shell\open\command", "", cmd)
    for ext in EXTENSIONS:
        _set(hk, app + r"\SupportedTypes", ext, "")
    _set(hk, CAPS_KEY, "ApplicationName", APP_NAME)
    _set(hk, CAPS_KEY, "ApplicationDescription", "Local DICOM viewer with linked SEG/SR/SC objects")
    for ext in EXTENSIONS:
        _set(hk, CAPS_KEY + r"\FileAssociations", ext, PROGID)
    _set(hk, r"Software\RegisteredApplications", REG_APP_NAME, CAPS_KEY)
    _notify_shell()


def unregister():
    import winreg
    hk = winreg.HKEY_CURRENT_USER
    _delete_tree(hk, rf"Software\Classes\{PROGID}")
    _delete_tree(hk, rf"Software\Classes\Applications\{APP_EXE}")
    _delete_tree(hk, r"Software\DicomViewerCustom")
    for ext in EXTENSIONS:
        try:
            with winreg.OpenKey(hk, rf"Software\Classes\{ext}\OpenWithProgids", 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, PROGID)
        except OSError:
            pass
        if _get(hk, rf"Software\Classes\{ext}") == PROGID:
            try:
                with winreg.OpenKey(hk, rf"Software\Classes\{ext}", 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, "")
            except OSError:
                pass
    try:
        with winreg.OpenKey(hk, r"Software\RegisteredApplications", 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, REG_APP_NAME)
    except OSError:
        pass
    _notify_shell()


def refresh_if_moved():
    """Keeps the registered command pointing at this exe after it was moved."""
    if not is_registered():
        return
    import winreg
    cmd, _ = _command()
    if _get(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROGID}\shell\open\command") != cmd:
        register()


def open_default_apps_settings():
    # Deep link to this app's page in Settings > Default apps (Windows 11); falls back to the list.
    for uri in (f"ms-settings:defaultapps?registeredAppUser={REG_APP_NAME}", "ms-settings:defaultapps"):
        try:
            os.startfile(uri)
            return
        except OSError:
            continue
    subprocess.Popen(["control", "/name", "Microsoft.DefaultPrograms"])
