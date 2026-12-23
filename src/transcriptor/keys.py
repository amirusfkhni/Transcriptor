"""API keys for the user's AI accounts, kept in Windows Credential Manager, the Mac's keychain
(or the system's keychain elsewhere), never in the settings file."""

from . import APP_NAME

_memory: dict = {}                    # when no keychain is available: remembered until the app closes


def _keyring():
    try:
        import sys

        import keyring
        from keyring.backends import fail
        if isinstance(keyring.get_keyring(), fail.Keyring) and sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring  # in case entry points weren't found
            keyring.set_keyring(WinVaultKeyring())
        elif isinstance(keyring.get_keyring(), fail.Keyring) and sys.platform == "darwin":
            from keyring.backends.macOS import Keyring as MacKeyring
            keyring.set_keyring(MacKeyring())
        if isinstance(keyring.get_keyring(), fail.Keyring):
            return None
        return keyring
    except Exception:
        return None


def stored_safely() -> bool:
    """False when keys can only be kept for this session (no system keychain)."""
    return _keyring() is not None


def get(service: str) -> str:
    kr = _keyring()
    if kr is not None:
        try:
            return (kr.get_password(APP_NAME, service) or "").strip()
        except Exception:
            pass
    return _memory.get(service, "")


def put(service: str, key: str) -> None:
    key = "".join(c for c in key if "!" <= c <= "~")       # pasting can bring spaces and line ends along
    _memory[service] = key
    kr = _keyring()
    if kr is None:
        return
    try:
        if key:
            kr.set_password(APP_NAME, service, key)
        else:
            kr.delete_password(APP_NAME, service)
    except Exception:
        pass
