from app.i18n import t


def test_all_languages_have_welcome() -> None:
    for language in ("en", "hi", "id", "zh"):
        assert t(language, "welcome")


def test_unknown_language_falls_back() -> None:
    assert t("xx", "home") == "Home"
