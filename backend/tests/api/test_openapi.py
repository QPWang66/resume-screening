"""The OpenAPI spec documents a concrete shape for every JSON response."""


def _untyped(schema: dict, components: dict) -> bool:
    if "$ref" in schema:
        return False
    if "anyOf" in schema or "oneOf" in schema:
        return any(_untyped(s, components) for s in schema.get("anyOf", schema.get("oneOf", [])))
    kind = schema.get("type")
    if kind is None:
        return True  # {}: anything goes
    if kind == "array":
        return _untyped(schema.get("items", {}), components)
    if kind == "object":
        return not schema.get("properties")
    return False


def test_openapi_has_no_untyped_responses(client):
    spec = client.get("/openapi.json").json()
    untyped = []
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            for code, response in op["responses"].items():
                if not code.startswith("2"):
                    continue
                json_body = response.get("content", {}).get("application/json")
                if json_body is not None and _untyped(json_body.get("schema", {}), spec["components"]):
                    untyped.append(f"{method.upper()} {path} {code}")
    assert untyped == []


def test_file_routes_document_their_media_types(client):
    paths = client.get("/openapi.json").json()["paths"]

    def media(path: str) -> set[str]:
        return set(paths[path]["get"]["responses"]["200"]["content"])

    assert media("/api/screening/{session_id}/export") == {"text/csv"}
    assert media("/api/screening/{session_id}/report") == {"text/html"}
    assert "application/json" not in media("/api/screening/{session_id}/resume/{candidate_id}")


def test_process_is_documented_as_202(client):
    op = client.get("/openapi.json").json()["paths"]["/api/screening/{session_id}/process"]["post"]
    assert "202" in op["responses"]
