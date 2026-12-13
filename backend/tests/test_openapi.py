import json

import yaml
from fastapi.testclient import TestClient

from app.core.config import REPO_ROOT
from app.main import create_app

METHODS = {"get", "post", "delete"}


def normalize(schema, components):
    if isinstance(schema, list):
        return [normalize(item, components) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        return normalize(components[schema["$ref"].rsplit("/", 1)[1]], components)
    return {
        key: normalize(value, components)
        for key, value in schema.items()
        if not (key == "title" and isinstance(value, str))
    }


def test_published_openapi_matches_contract():
    client = TestClient(create_app())
    assert client.get("/docs").status_code == 200
    runtime = client.get("/openapi.json").json()
    contract = yaml.safe_load((REPO_ROOT / "docs/openapi.yaml").read_text(encoding="utf-8"))
    assert runtime["openapi"] == contract["openapi"]
    assert runtime["info"]["version"] == contract["info"]["version"]
    assert runtime["components"]["securitySchemes"] == contract["components"]["securitySchemes"]
    prefix = contract["servers"][0]["url"]
    assert set(runtime["paths"]) == {prefix + path for path in contract["paths"]}

    runtime_schemas = runtime["components"]["schemas"]
    contract_schemas = contract["components"]["schemas"]
    for path, expected_path in contract["paths"].items():
        actual_path = runtime["paths"][prefix + path]
        assert set(actual_path) == set(expected_path) & METHODS
        for method in actual_path:
            actual = actual_path[method]
            expected = expected_path[method]
            assert actual["operationId"] == expected["operationId"]
            assert {json.dumps(item, sort_keys=True) for item in actual.get("security", [])} == {
                json.dumps(item, sort_keys=True) for item in expected.get("security", [])
            }
            assert normalize(actual.get("parameters", []), runtime_schemas) == normalize(
                expected_path.get("parameters", []), contract_schemas,
            )
            assert normalize(actual.get("requestBody"), runtime_schemas) == normalize(
                expected.get("requestBody"), contract_schemas,
            ), (path, method)
            assert actual["responses"].keys() == expected["responses"].keys()
            for status, response in actual["responses"].items():
                assert normalize(response.get("content"), runtime_schemas) == normalize(
                    expected["responses"][status].get("content"), contract_schemas,
                ), (path, method, status)


def test_frontend_reexports_canonical_typescript_contract():
    frontend_types = REPO_ROOT / "frontend/src/shared/types/api.ts"
    typescript_contract = "../../../../contracts/api-types"
    assert frontend_types.read_text(encoding="utf-8").strip() == f'export type * from "{typescript_contract}";'
    assert (frontend_types.parent / f"{typescript_contract}.ts").resolve() == REPO_ROOT / "contracts/api-types.ts"
