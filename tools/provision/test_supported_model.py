"""Supported trusted-administration model and unprivileged role boundaries."""
import json
import os
import secrets
import signal

import pytest

from test_minio_setup import cli, deny, fixture, manifest, run_apply, s3, setup, write_json
from test_review_regressions import admin_mc, crash_script, kill_owned, wait_stopped


def test_exclusive_admin_attestation_is_required_before_secret_or_state_access(tmp_path):
    specfile, state = tmp_path / "spec.json", tmp_path / "no-state"
    write_json(specfile, manifest("attestation"))
    adminfile = tmp_path / "not-a-credential-file"
    os.mkfifo(adminfile, 0o600)
    result = cli("--spec", specfile, "--apply", "--endpoint", "http://127.0.0.1:1", "--admin-file", adminfile, "--state-dir", state)
    assert result.returncode != 0 and "requires --exclusive-admin" in result.stderr
    assert not state.exists()
    with pytest.raises(setup.Refusal, match="requires --exclusive-admin"):
        setup.apply({}, "invalid", {}, state, [])
    assert not state.exists()
    plan = cli("--spec", specfile, "--exclusive-admin", "--admin-file", adminfile, "--state-dir", state)
    assert plan.returncode == 0
    assert json.loads(plan.stdout)["requires_exclusive_trusted_administration"] is True
    assert not state.exists()
    explicit = cli("--spec", specfile, "--plan", "--admin-file", adminfile, "--state-dir", state)
    assert explicit.returncode == 0 and explicit.stdout == plan.stdout
    conflict = cli("--spec", specfile, "--plan", "--apply")
    assert conflict.returncode != 0 and not state.exists()


def test_scoped_roles_cannot_change_binding_privacy_iam_or_other_workspace(fixture):
    f = fixture
    specfile, state = f["dir"] / "spec.json", f["dir"] / "state"
    spec = manifest("scopedroles")
    spec["channels"], spec["readers"] = ["phone"], {"speaker": ["phone"]}
    write_json(specfile, spec)
    assert run_apply(f, specfile, state).returncode == 0
    second_spec, second_state = f["dir"] / "other-spec.json", f["dir"] / "other-state"
    other_spec = manifest("separate")
    other_spec["channels"], other_spec["readers"] = ["phone"], {"speaker": ["phone"]}
    write_json(second_spec, other_spec)
    assert run_apply(f, second_spec, second_state).returncode == 0
    writer = json.loads((state / "writer.json").read_text())
    reader = json.loads((state / "reader-speaker.json").read_text())
    other_writer = json.loads((second_state / "writer.json").read_text())
    admin = s3(f["endpoint"], f["admin"])
    bucket, other_bucket = spec["bucket"], other_spec["bucket"]
    marker = ".earshot-provisioner/binding.json"
    binding = admin.get_object(Bucket=bucket, Key=marker)["Body"].read()
    s3(f["endpoint"], other_writer).put_object(Bucket=other_bucket, Key="phone/foreign", Body=b"another-workspace")
    admin.put_object(Bucket=bucket, Key="alarm/neighbor", Body=b"neighbor")
    assert admin.get_object(Bucket=other_bucket, Key="phone/foreign")["Body"].read() == b"another-workspace"
    assert admin.get_object(Bucket=bucket, Key="alarm/neighbor")["Body"].read() == b"neighbor"
    public_policy = json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": ["*"]}, "Action": ["s3:GetObject"], "Resource": [f"arn:aws:s3:::{bucket}/*"]}]})
    for credential in (writer, reader):
        client = s3(f["endpoint"], credential)
        deny(lambda: client.get_object(Bucket=bucket, Key=marker))
        deny(lambda: client.put_object(Bucket=bucket, Key=marker, Body=b"{}"))
        deny(lambda: client.delete_object(Bucket=bucket, Key=marker))
        deny(lambda: client.delete_bucket(Bucket=bucket))
        deny(lambda: client.create_bucket(Bucket="earshot-unauthorized"))
        deny(lambda: client.put_bucket_policy(Bucket=bucket, Policy=public_policy))
        deny(lambda: client.get_object(Bucket=bucket, Key="alarm/neighbor"))
        deny(lambda: client.put_object(Bucket=bucket, Key="alarm/neighbor", Body=b"overwrite"))
        deny(lambda: client.list_objects_v2(Bucket=bucket, Prefix="alarm/"))
        deny(lambda: client.get_object(Bucket=other_bucket, Key="phone/foreign"))
        deny(lambda: client.list_objects_v2(Bucket=other_bucket, Prefix="phone/"))
        deny(lambda: client.put_object(Bucket=other_bucket, Key="phone/foreign", Body=b"overwrite"))
    anon = s3(f["endpoint"], unsigned=True)
    for target, key in ((bucket, "alarm/neighbor"), (other_bucket, "phone/foreign")):
        deny(lambda: anon.get_object(Bucket=target, Key=key))
        deny(lambda: anon.list_objects_v2(Bucket=target, Prefix=key.split("/")[0] + "/"))
    assert admin.get_object(Bucket=bucket, Key=marker)["Body"].read() == binding
    # Reader credentials also cannot invoke MinIO's user administration API.
    cfg = f["dir"] / "reader-admin-probe"
    cfg.mkdir(mode=0o700)
    operator = setup.Minio(f["endpoint"], reader, cfg)
    with pytest.raises(setup.Refusal):
        operator.add_user({"access_key": "unprivileged-fixture-user", "secret_key": "synthetic-not-a-real-secret"})
    assert run_apply(f, specfile, state).returncode == 0
    assert admin.get_object(Bucket=bucket, Key="alarm/neighbor")["Body"].read() == b"neighbor"
    assert admin.get_object(Bucket=other_bucket, Key="phone/foreign")["Body"].read() == b"another-workspace"


@pytest.mark.parametrize("drift", ["object", "public-policy", "binding"])
def test_observed_drift_before_reader_attachment_refuses_without_grant(fixture, drift):
    f = fixture
    specfile, state = f["dir"] / "spec.json", f["dir"] / "state"
    spec = manifest("attachdrift")
    spec["channels"], spec["readers"] = ["phone"], {"speaker": ["phone"]}
    write_json(specfile, spec)
    # Pause after recording the intended attachment but before its final guard.
    injected = """original=m.atomic_json
paused=False
def save(path,value,**kwargs):
 global paused
 result=original(path,value,**kwargs)
 if not paused and value.get('progress') == 'attaching policy for reader-speaker':
  paused=True
  os.kill(os.getpid(),19)
 return result
m.atomic_json=save
"""
    process = crash_script(f, specfile, state, injected)
    admin = s3(f["endpoint"], f["admin"])
    try:
        wait_stopped(process)
        journal = json.loads((state / "state.json").read_text())
        identity = journal["identities"]["reader-speaker"]
        assert identity["user_attempted"] and not identity["attachment_confirmed"]
        bucket = spec["bucket"]
        if drift == "object":
            admin.put_object(Bucket=bucket, Key="phone/unexpected", Body=b"retain")
        elif drift == "public-policy":
            document = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": ["*"]}, "Action": ["s3:GetObject"], "Resource": [f"arn:aws:s3:::{bucket}/public/*"]}]}
            admin.put_bucket_policy(Bucket=bucket, Policy=json.dumps(document))
        else:
            admin.put_object(Bucket=bucket, Key=".earshot-provisioner/binding.json", Body=b"{}")
        os.kill(process.pid, signal.SIGCONT)
        stdout, stderr = process.communicate(timeout=30)
        expected = {"object": "unexpected objects", "public-policy": "bucket has a policy", "binding": "binding mismatch"}[drift]
        assert process.returncode != 0 and expected in stderr
    finally:
        kill_owned(process)
    updated = json.loads((state / "state.json").read_text())
    assert not updated["complete"] and not updated["identities"]["reader-speaker"]["attachment_confirmed"]
    info = admin_mc(f)("admin", "user", "info", "fixture", identity["access_key"])
    assert info.returncode == 0 and not json.loads(info.stdout).get("policyName")
    deny(lambda: s3(f["endpoint"], identity).list_objects_v2(Bucket=bucket, Prefix="phone/"))
    deny(lambda: s3(f["endpoint"], identity).get_object(Bucket=bucket, Key="phone/unexpected"))
    assert not (state / "reader-speaker.json").exists() and not (state / "writer.json").exists()
    assert identity["secret_key"] not in stdout + stderr
    if drift == "object":
        assert admin.get_object(Bucket=bucket, Key="phone/unexpected")["Body"].read() == b"retain"


def test_deleting_local_handoff_is_not_provider_revocation(fixture):
    f = fixture
    specfile, state = f["dir"] / "spec.json", f["dir"] / "state"
    write_json(specfile, manifest("localdelete"))
    assert run_apply(f, specfile, state).returncode == 0
    path = state / "reader-speaker.json"
    reader = json.loads(path.read_text())
    admin = s3(f["endpoint"], f["admin"])
    admin.put_object(Bucket=reader["bucket"], Key="phone/retained", Body=b"present")
    client = s3(f["endpoint"], reader)
    path.unlink()
    assert client.get_object(Bucket=reader["bucket"], Key="phone/retained")["Body"].read() == b"present"
    result = run_apply(f, specfile, state)
    assert result.returncode != 0 and "handoff is missing" in result.stderr
    mc = admin_mc(f)
    assert mc("admin", "user", "disable", "fixture", reader["access_key"]).returncode == 0
    deny(lambda: client.get_object(Bucket=reader["bucket"], Key="phone/retained"))
    assert not path.exists()


@pytest.mark.parametrize("channels,grants", [(["replies"], ["replies"]), (["phone", "replies"], ["replies"]), (["replies", "phone"], ["replies"]), (["phone", "replies"], ["phone"])])
def test_reserved_replies_refused_offline_and_before_apply_secret_or_provider(tmp_path, monkeypatch, channels, grants):
    specfile, state = tmp_path / "spec.json", tmp_path / "no-state"
    spec = manifest("reserved")
    spec["channels"], spec["readers"] = channels, {"speaker": grants}
    write_json(specfile, spec)
    adminfile = tmp_path / "admin-must-not-be-opened"
    os.mkfifo(adminfile, 0o600)
    for mode in ([], ["--plan"], ["--apply", "--exclusive-admin"]):
        result = cli("--spec", specfile, *mode, "--endpoint", "http://127.0.0.1:1", "--admin-file", adminfile, "--state-dir", state)
        assert result.returncode != 0 and "replies is reserved" in result.stderr
        assert not state.exists()
    # Make secret reads, state writes and provider construction fail if validation reaches them.
    def forbidden(*args, **kwargs):
        pytest.fail("reserved-channel validation reached a side-effect boundary")
    monkeypatch.setattr(setup, "protected_file", forbidden)
    monkeypatch.setattr(setup, "private_dir", forbidden)
    monkeypatch.setattr(setup, "Minio", forbidden)
    assert setup.main(["--spec", str(specfile), "--apply", "--exclusive-admin", "--endpoint", "http://127.0.0.1:1", "--admin-file", str(adminfile), "--state-dir", str(state)]) == 1
    assert not state.exists()


def test_self_service_child_is_parent_bounded_and_parent_disable_revokes_it(fixture):
    f = fixture
    specfile, state = f["dir"] / "spec.json", f["dir"] / "state"
    spec = manifest("selfservice")
    spec["channels"], spec["readers"] = ["phone"], {"speaker": ["phone"]}
    write_json(specfile, spec)
    assert run_apply(f, specfile, state).returncode == 0
    writer = json.loads((state / "writer.json").read_text())
    reader = json.loads((state / "reader-speaker.json").read_text())
    cfg = f["dir"] / "writer-self-service"
    cfg.mkdir(mode=0o700)
    parent = setup.Minio(f["endpoint"], writer, cfg)
    broad = cfg / "broad-session.json"
    write_json(broad, {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["s3:*"], "Resource": ["*"]}]})
    # A writer may mint its OWN child, but not one belonging to a reader.
    with pytest.raises(setup.Refusal):
        parent.mc(["admin", "user", "svcacct", "add", "setup", reader["access_key"], "--policy", str(broad)])
    created = parent.mc(["admin", "user", "svcacct", "add", "setup", writer["access_key"], "--policy", str(broad)])
    assert created.get("accessKey") and created.get("secretKey"), "provider did not return child credentials"
    child = {"access_key": created["accessKey"], "secret_key": created["secretKey"]}
    client = s3(f["endpoint"], child)
    admin = s3(f["endpoint"], f["admin"])
    bucket = spec["bucket"]
    other_bucket = "earshot-child-other-" + secrets.token_hex(4)
    admin.create_bucket(Bucket=other_bucket)
    admin.put_object(Bucket=other_bucket, Key="phone/foreign", Body=b"other-workspace")
    admin.put_object(Bucket=bucket, Key="alarm/neighbor", Body=b"neighbor")
    client.put_object(Bucket=bucket, Key="phone/child", Body=b"allowed")
    assert admin.get_object(Bucket=bucket, Key="phone/child")["Body"].read() == b"allowed"
    deny(lambda: client.get_object(Bucket=bucket, Key="phone/child"))
    deny(lambda: client.list_objects_v2(Bucket=bucket, Prefix="phone/"))
    deny(lambda: client.delete_object(Bucket=bucket, Key="phone/child"))
    deny(lambda: client.get_object(Bucket=bucket, Key="alarm/neighbor"))
    deny(lambda: client.put_object(Bucket=bucket, Key="alarm/neighbor", Body=b"denied"))
    deny(lambda: client.get_object(Bucket=other_bucket, Key="phone/foreign"))
    deny(lambda: client.list_objects_v2(Bucket=other_bucket, Prefix="phone/"))
    deny(lambda: client.put_object(Bucket=other_bucket, Key="phone/foreign", Body=b"denied"))
    # Conservative reapply inventories children but never removes them automatically.
    retry = run_apply(f, specfile, state)
    assert retry.returncode != 0 and "user has service accounts" in retry.stderr
    assert not json.loads((state / "state.json").read_text())["complete"]
    client.put_object(Bucket=bucket, Key="phone/still-active", Body=b"not-revoked-by-reapply")
    mc = admin_mc(f)
    assert mc("admin", "user", "disable", "fixture", writer["access_key"]).returncode == 0
    deny(lambda: s3(f["endpoint"], writer).put_object(Bucket=bucket, Key="phone/parent-disabled", Body=b"denied"))
    deny(lambda: client.put_object(Bucket=bucket, Key="phone/child-disabled", Body=b"denied"))
    assert admin.get_object(Bucket=other_bucket, Key="phone/foreign")["Body"].read() == b"other-workspace"
    for credentials in (writer, reader, child):
        assert credentials["secret_key"] not in retry.stdout + retry.stderr
