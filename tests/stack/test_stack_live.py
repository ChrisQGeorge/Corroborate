"""The fixtures work against a running instance."""
import uuid


def test_edge_is_reachable_over_verified_tls(edge_client, stack_url, stack_ca):
    assert stack_ca.is_file() and not stack_url.endswith(":8443")
    assert edge_client.get("/api/me").status_code == 401


def test_kcadm_and_mailpit_reach_the_instance(kcadm, mailpit, stack_exec):
    assert kcadm.json("get", "realms/corroborate")["realm"] == "corroborate"
    name = "probe" + uuid.uuid4().hex[:8]
    email = f"{name}@corroborate.test"
    kcadm.run("create", "users", "-r", "corroborate", "-s", f"username={name}", "-s", f"email={email}",
              "-s", "enabled=true", "-s", "firstName=Probe", "-s", "lastName=User")
    uid = kcadm.json("get", "users", "-r", "corroborate", "-q", f"username={name}", "-q", "exact=true")[0]["id"]
    try:
        kcadm.run("update", f"users/{uid}/execute-actions-email", "-r", "corroborate", "-b", '["VERIFY_EMAIL"]')
        assert mailpit.wait_for(to=email)["To"][0]["Address"] == email
    finally:
        kcadm.run("delete", f"users/{uid}", "-r", "corroborate")
    assert stack_exec("valkey", "id", "-u").stdout.strip() == "999"
