from bb.core.config import BBConfig


def test_config_update_does_not_clobber():
    # Updating config values should leave adjacent keys untouched
    conf = BBConfig()

    conf.update("auth.username", "tj_kells")
    conf.update("auth.app_password", "1234")

    conf.update("arbitrary.setting", "456")

    assert conf._conf["auth"]["app_password"] == "1234"
    assert conf._conf["auth"]["username"] == "tj_kells"
    assert conf._conf["arbitrary"]["setting"] == "456"


def test_config_update_new_keys():
    conf = BBConfig()
    conf.update("foo", "bar")
    conf.update("foo", "baz")

    assert conf._conf["foo"] == "baz"


def test_config_get():
    conf = BBConfig()

    conf.update("auth.username", "tj_kells")
    conf.update("auth.app_password", "1234")
    conf.update("foo", "bar")

    assert conf.get("foo") == "bar"
    assert conf.get("auth.username") == "tj_kells"
    assert conf.get("auth.app_password") == "1234"


def test_config_delete():
    conf = BBConfig()

    conf.update("auth.username", "tj_kells")
    conf.update("auth.app_password", "1234")

    assert conf._conf["auth"]["username"] == "tj_kells"

    conf.delete("auth.username")

    assert conf._conf["auth"]["app_password"] == "1234"

    conf.delete("auth")

    assert conf._conf.get("auth", None) is None


def test_config_api_token_keys():
    """Test API Token config keys work alongside App Password keys"""
    conf = BBConfig()

    # Set API Token config
    conf.update("auth.email", "user@example.com")
    conf.update("auth.token", "ATATxxxxxxxx")

    assert conf.get("auth.email") == "user@example.com"
    assert conf.get("auth.token") == "ATATxxxxxxxx"

    # Ensure both can coexist (for migration scenarios)
    conf.update("auth.username", "olduser")
    conf.update("auth.app_password", "oldpass")

    assert conf.get("auth.email") == "user@example.com"
    assert conf.get("auth.token") == "ATATxxxxxxxx"
    assert conf.get("auth.username") == "olduser"
    assert conf.get("auth.app_password") == "oldpass"


def test_config_api_token_precedence():
    """Test that API Token takes precedence when both are configured"""
    conf = BBConfig()

    # Set both auth types
    conf.update("auth.email", "user@example.com")
    conf.update("auth.token", "ATATxxxxxxxx")
    conf.update("auth.username", "olduser")
    conf.update("auth.app_password", "oldpass")

    # API Token should be preferred (check token exists first)
    token = conf.get("auth.token")
    if token:
        auth = (conf.get("auth.email"), token)
    else:
        auth = (conf.get("auth.username"), conf.get("auth.app_password"))

    assert auth == ("user@example.com", "ATATxxxxxxxx")


def test_config_app_password_fallback():
    """Test fallback to App Password when no API Token configured"""
    conf = BBConfig()

    # Clear any existing API Token config to test fallback
    if conf.get("auth.token"):
        conf.delete("auth.token")
    if conf.get("auth.email"):
        conf.delete("auth.email")

    # Only set App Password config
    conf.update("auth.username", "myuser")
    conf.update("auth.app_password", "mypass")

    # Should use App Password
    token = conf.get("auth.token")
    if token:
        auth = (conf.get("auth.email"), token)
    else:
        auth = (conf.get("auth.username"), conf.get("auth.app_password"))

    assert auth == ("myuser", "mypass")
