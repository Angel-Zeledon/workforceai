from app.redact import redact_secrets


def test_clave_es_secreto_solo_con_digito():
    frase = "Faltan datos clave: listado de roles y salarios"
    assert redact_secrets(frase) == frase
    assert "Abc12345" not in redact_secrets("la clave: Abc12345 del wifi")
