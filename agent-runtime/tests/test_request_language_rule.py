from app.security import language_rule


def test_work_follows_the_language_of_the_request():
    assert "idioma de la solicitud" in language_rule("es")
    assert "request's language" in language_rule("en")
