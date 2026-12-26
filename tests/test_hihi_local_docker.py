"""Hi Hi (deploy/desktop/hihi) must use this machine's Docker even when the account's default
Docker context, or DOCKER_HOST, points at another box."""
import os
import re
import subprocess

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy", "desktop", "hihi")

FAKE = """#!/bin/sh
case "$1 $2" in
  "context inspect") echo "$FAKE_HOST" ;;
  "context show") echo fake ;;
esac
"""


def pick(tmp_path, context_host, **env):
    """Run local_docker with a fake docker; returns (DOCKER_CONTEXT, DOCKER_HOST, message)."""
    fake = tmp_path / "docker"
    fake.write_text(FAKE)
    fake.chmod(0o755)
    src = open(APP).read()
    func = re.search(r"^local_docker\(\) \{.*?^\}", src, re.M | re.S).group(0)
    script = f'say() {{ echo "$*"; }}\n{func}\nlocal_docker\necho "ctx=${{DOCKER_CONTEXT:-}} host=${{DOCKER_HOST:-}}"\n'
    base = {k: v for k, v in os.environ.items() if k not in ("DOCKER_CONTEXT", "DOCKER_HOST")}
    out = subprocess.run(["bash", "-uc", script], text=True, capture_output=True, check=True,
                         env={**base, "PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_HOST": context_host, **env})
    *msg, last = out.stdout.strip().splitlines()
    ctx, host = re.fullmatch(r"ctx=(.*) host=(.*)", last).groups()
    return ctx, host, " ".join(msg)


def test_remote_context_is_replaced_and_said(tmp_path):
    ctx, host, msg = pick(tmp_path, "ssh://root@tower")
    assert (ctx, host) == ("default", "") and "another machine" in msg


def test_remote_docker_host_is_replaced(tmp_path):
    ctx, host, msg = pick(tmp_path, "unix:///var/run/docker.sock", DOCKER_HOST="tcp://10.0.0.2:2375")
    assert (ctx, host) == ("default", "") and msg


def test_local_docker_is_left_alone(tmp_path):
    assert pick(tmp_path, "unix:///var/run/docker.sock") == ("", "", "")


def test_local_custom_socket_is_left_alone(tmp_path):
    assert pick(tmp_path, "unix:///home/me/.docker/desktop/docker.sock", DOCKER_CONTEXT="desktop-linux") == (
        "desktop-linux", "", "")
