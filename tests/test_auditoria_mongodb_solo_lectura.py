import pytest

from scripts.auditoria_mongodb_solo_lectura import (
    construir_uri,
    validar_operacion,
)


def test_solo_permite_operaciones_de_metadatos():
    assert validar_operacion("overview") == "overview"
    assert validar_operacion("collections") == "collections"


@pytest.mark.parametrize("operation", ["sample", "documents", "dump", ""])
def test_rechaza_operaciones_que_podrian_exponer_documentos(operation):
    with pytest.raises(ValueError):
        validar_operacion(operation)


def test_uri_codifica_credenciales_y_base_de_datos():
    uri = construir_uri("cluster.example.mongodb.net", "user+name", "p@ss/word", "elegan-prod")
    assert "user%2Bname" in uri
    assert "p%40ss%2Fword" in uri
    assert "/elegan-prod?" in uri


@pytest.mark.parametrize(
    "host",
    ["", "mongodb+srv://cluster.example.net", "cluster.example.net/db", "user@cluster.example.net"],
)
def test_rechaza_hostnames_ambiguos(host):
    with pytest.raises(ValueError):
        construir_uri(host, "user", "password", "elegan-prod")
