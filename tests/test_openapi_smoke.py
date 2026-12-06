"""
Smoke test to verify the FastAPI application can generate an OpenAPI schema without errors.
This test would catch import errors or configuration issues that prevent the app from starting.
This test does NOT require a database connection.
"""
import pytest


def test_openapi_schema_generates():
    """Test that the OpenAPI schema can be generated without errors."""
    try:
        from app.main import app
        schema = app.openapi()
        assert schema is not None
        assert "openapi" in schema
        assert "info" in schema
        assert "paths" in schema
        assert schema["info"]["title"] == "CRM SaaS"
    except Exception as e:
        pytest.fail(f"OpenAPI schema generation failed: {e}")


def test_openapi_schema_has_required_fields():
    """Test that the OpenAPI schema has required fields."""
    from app.main import app
    schema = app.openapi()
    
    # Check basic OpenAPI structure
    assert schema["openapi"].startswith("3.")
    assert schema["info"]["title"] == "CRM SaaS"
    assert schema["info"]["version"]
    
    # Check that paths exist (should have at least some endpoints)
    assert len(schema["paths"]) > 0
    
    # Check that components/schemas exist
    assert "components" in schema
    assert "schemas" in schema["components"]
