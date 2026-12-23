"""The public edge serves neither the admin API nor the master realm. Marked `edge`; same env as test_edge_spoof.py.

The byte-exact variants are in tests/stack/test_edge_admin_live.py.
"""
import pytest

pytestmark = pytest.mark.edge


@pytest.mark.parametrize("path", ["/auth/admin", "/auth/admin/master/console/", "/auth/realms/master",
                                  "/auth/realms/master/.well-known/openid-configuration", "/AUTH/ADMIN", "/auth"])
def test_admin_and_master_are_not_public(client, path):
    r = client.get(path)
    assert (r.status_code, r.text) == (404, "not found")


def test_application_realm_is_public(client):
    assert client.get("/auth/realms/corroborate/.well-known/openid-configuration").status_code == 200
