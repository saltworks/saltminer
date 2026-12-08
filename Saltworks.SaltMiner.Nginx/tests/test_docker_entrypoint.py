"""Tests for Saltworks.SaltMiner.Nginx/docker-entrypoint.sh.

The real entrypoint runs under /bin/sh against temporary directories, with the
nginx binary replaced by a stub that records how it was called. openssl and
envsubst are the real host tools, matching what the image provides.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

NGINX_SOURCE_DIR = Path(__file__).resolve().parent.parent
ENTRYPOINT = NGINX_SOURCE_DIR / "docker-entrypoint.sh"
REAL_NGINX_CONF = NGINX_SOURCE_DIR / "nginx.conf"
LEGACY_CERT = Path(__file__).resolve().parent / "fixtures" / "legacy-shared-saltminer.crt"

CERT = "saltminer.crt"
KEY = "saltminer.key"
MARKER = ".saltminer-generated-cert"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

@dataclass
class Env:
    defaults: Path
    customer: Path
    live: Path
    nginx_calls: Path
    base_env: dict[str, str]


@dataclass
class Result:
    returncode: int
    output: str
    nginx_calls: list[str]


def openssl(*args: str, input_bytes: bytes | None = None) -> bytes:
    return subprocess.run(
        ["openssl", *args], input=input_bytes, check=True, capture_output=True
    ).stdout


def make_pair(directory: Path, days: int = 365, cn: str = "customer.example.com") -> None:
    """Writes a valid RSA cert/key pair, standing in for a customer-supplied one."""
    directory.mkdir(parents=True, exist_ok=True)
    openssl(
        "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", str(days),
        "-subj", f"/CN={cn}", "-addext", f"subjectAltName=DNS:{cn}",
        "-keyout", str(directory / KEY), "-out", str(directory / CERT),
    )


def make_expired_pair(directory: Path) -> None:
    """Writes a pair whose certificate expired yesterday."""
    directory.mkdir(parents=True, exist_ok=True)
    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-out", str(directory / KEY))
    start = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y%m%d%H%M%SZ")
    end = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y%m%d%H%M%SZ")
    if _openssl_supports_not_after():
        openssl(
            "req", "-x509", "-new", "-key", str(directory / KEY),
            "-subj", "/CN=expired.example.com",
            "-not_before", start, "-not_after", end, "-out", str(directory / CERT),
        )
    else:
        _expired_via_ca(directory, start, end)


def _openssl_supports_not_after() -> bool:
    probe = subprocess.run(["openssl", "req", "-help"], capture_output=True, text=True)
    return "-not_after" in (probe.stdout + probe.stderr)


def _expired_via_ca(directory: Path, start: str, end: str) -> None:
    """OpenSSL 3.0 `req` cannot backdate; use `ca` with an explicit validity window."""
    ca_dir = directory.parent / "ca-work"
    ca_dir.mkdir(exist_ok=True)
    (ca_dir / "index.txt").write_text("")
    (ca_dir / "serial").write_text("01\n")
    (ca_dir / "ca.cnf").write_text(
        "[ca]\ndefault_ca=d\n[d]\n"
        f"dir={ca_dir}\ndatabase=$dir/index.txt\nserial=$dir/serial\n"
        "new_certs_dir=$dir\ndefault_md=sha256\npolicy=p\nunique_subject=no\n"
        "[p]\ncommonName=supplied\n"
    )
    openssl("req", "-new", "-key", str(directory / KEY), "-subj", "/CN=expired.example.com",
            "-out", str(ca_dir / "req.csr"))
    openssl("ca", "-batch", "-config", str(ca_dir / "ca.cnf"), "-selfsign",
            "-keyfile", str(directory / KEY), "-in", str(ca_dir / "req.csr"),
            "-startdate", start, "-enddate", end, "-out", str(directory / CERT))


def fingerprint(cert: Path) -> str:
    out = openssl("x509", "-in", str(cert), "-noout", "-fingerprint", "-sha256").decode()
    return out.strip().split("=", 1)[1]


def cert_text(cert: Path) -> str:
    return openssl("x509", "-in", str(cert), "-noout", "-text").decode()


def spki_sha256_of_cert(cert: Path) -> str:
    pub = openssl("x509", "-in", str(cert), "-noout", "-pubkey")
    der = openssl("pkey", "-pubin", "-outform", "DER", input_bytes=pub)
    return openssl("dgst", "-sha256", "-r", input_bytes=der).decode().split()[0]


def subject_cn(cert: Path) -> str:
    """Returns the subject CN. RFC2253 output is identical across OpenSSL
    releases; the default format changed ('CN = x' in 3.0, 'CN=x' later)."""
    subject = openssl("x509", "-in", str(cert), "-noout", "-subject",
                      "-nameopt", "RFC2253").decode().strip()
    subject = subject.removeprefix("subject=")
    match = re.search(r"(?:^|,)CN=([^,]+)", subject)
    assert match, subject
    return match.group(1)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    defaults = tmp_path / "defaults"
    customer = tmp_path / "customer"
    live = tmp_path / "live"
    for d in (defaults, customer, live):
        d.mkdir()
    (defaults / "nginx.conf").write_bytes(REAL_NGINX_CONF.read_bytes())

    nginx_calls = tmp_path / "nginx-calls.log"
    stub = tmp_path / "nginx-stub"
    # Records each invocation; `-t` exit code is controllable per test.
    stub.write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> "{nginx_calls}"\n'
        'if [ "$1" = "-t" ]; then exit "${STUB_NGINX_T_RC:-0}"; fi\n'
        "exit 0\n"
    )
    stub.chmod(0o755)

    base_env = {
        "PATH": os.environ["PATH"],
        "SM_NGINX_DEFAULTS_DIR": str(defaults),
        "SM_NGINX_CUSTOMER_DIR": str(customer),
        "SM_NGINX_LIVE_DIR": str(live),
        "SM_NGINX_BIN": str(stub),
        "KIBANA_URL": "http://kibana:5601",
        "KIBANA_HOST": "kibana",
        "SM_PUBLIC_HOSTNAME": "saltminer.example.com",
    }
    return Env(defaults, customer, live, nginx_calls, base_env)


def run(env: Env, **overrides: str | None) -> Result:
    process_env = dict(env.base_env)
    for name, value in overrides.items():
        if value is None:
            process_env.pop(name, None)
        else:
            process_env[name] = value
    proc = subprocess.run(
        ["sh", str(ENTRYPOINT)], env=process_env, capture_output=True, text=True,
        stdin=subprocess.DEVNULL, start_new_session=True, timeout=60,
    )
    calls = env.nginx_calls.read_text().splitlines() if env.nginx_calls.exists() else []
    return Result(proc.returncode, proc.stdout + proc.stderr, calls)


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #

class TestGeneration:

    def test_generates_a_per_instance_ec_pair_when_none_is_present(self, env: Env) -> None:
        result = run(env)

        assert result.returncode == 0, result.output
        text = cert_text(env.customer / CERT)
        assert "ASN1 OID: prime256v1" in text
        assert subject_cn(env.customer / CERT) == "saltminer.example.com"
        assert "DNS:saltminer.example.com" in text
        assert "DNS:localhost" in text and "IP Address:127.0.0.1" in text
        assert "TLS Web Server Authentication" in text
        assert "CA:FALSE" in text

    def test_generated_certificate_is_valid_for_825_days(self, env: Env) -> None:
        run(env)

        end = openssl("x509", "-in", str(env.customer / CERT), "-noout", "-enddate").decode()
        not_after = datetime.strptime(end.strip().split("=", 1)[1], "%b %d %H:%M:%S %Y %Z")
        days = (not_after.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).days
        assert 823 <= days <= 825

    def test_two_instances_never_share_a_key(self, env: Env, tmp_path: Path) -> None:
        run(env)
        first = spki_sha256_of_cert(env.customer / CERT)
        for f in (CERT, KEY, MARKER):
            (env.customer / f).unlink()

        run(env)

        assert spki_sha256_of_cert(env.customer / CERT) != first

    def test_private_keys_are_readable_only_by_owner(self, env: Env) -> None:
        run(env)

        assert mode(env.customer / KEY) == 0o600
        assert mode(env.live / KEY) == 0o600

    def test_writes_marker_matching_the_generated_certificate(self, env: Env) -> None:
        run(env)

        assert (env.customer / MARKER).read_text().strip() == fingerprint(env.customer / CERT)

    def test_leaves_no_temporary_files_behind(self, env: Env) -> None:
        run(env)

        assert not [p for p in env.customer.iterdir() if p.name.startswith(".tls-gen.")]

    def test_reuses_the_generated_certificate_on_restart(self, env: Env) -> None:
        run(env)
        first = fingerprint(env.customer / CERT)

        result = run(env)

        assert result.returncode == 0
        assert fingerprint(env.customer / CERT) == first
        assert "Using previously generated self-signed certificate" in result.output

    def test_maps_ip_entries_to_ip_sans_and_names_to_dns_sans(self, env: Env) -> None:
        result = run(env, SM_PUBLIC_HOSTNAME=" saltminer , saltminer.corp.local,10.0.4.20,fd00::20 ")

        assert result.returncode == 0, result.output
        text = cert_text(env.customer / CERT)
        assert subject_cn(env.customer / CERT) == "saltminer"
        assert "DNS:saltminer," in text
        assert "DNS:saltminer.corp.local" in text
        assert "IP Address:10.0.4.20" in text
        assert re.search(r"IP Address:FD00:0:0:0:0:0:0:20", text, re.IGNORECASE)

    def test_warns_and_still_starts_when_hostname_is_unset(self, env: Env) -> None:
        result = run(env, SM_PUBLIC_HOSTNAME=None)

        assert result.returncode == 0, result.output
        assert "SM_PUBLIC_HOSTNAME is not set" in result.output
        assert "DNS:localhost" in cert_text(env.customer / CERT)

    @pytest.mark.parametrize("bad", ["evil/CN=x", "a,b c", "host;rm", "x,DNS:y=z"])
    def test_rejects_hostnames_that_could_inject_openssl_syntax(self, env: Env, bad: str) -> None:
        result = run(env, SM_PUBLIC_HOSTNAME=bad)

        assert result.returncode != 0
        assert "invalid characters" in result.output
        assert not (env.customer / CERT).exists()
        assert not (env.customer / KEY).exists()
        assert result.nginx_calls == []


class TestCustomerCertificates:

    def test_keeps_a_valid_customer_pair_untouched(self, env: Env) -> None:
        make_pair(env.customer)
        cert_before = (env.customer / CERT).read_bytes()
        key_before = (env.customer / KEY).read_bytes()

        result = run(env)

        assert result.returncode == 0, result.output
        assert (env.customer / CERT).read_bytes() == cert_before
        assert (env.customer / KEY).read_bytes() == key_before
        assert (env.live / CERT).read_bytes() == cert_before
        assert not (env.customer / MARKER).exists()
        assert "Using customer-supplied certificate" in result.output

    def test_removes_the_marker_when_a_customer_pair_replaces_a_generated_one(self, env: Env) -> None:
        run(env)
        make_pair(env.customer)

        result = run(env)

        assert result.returncode == 0, result.output
        assert not (env.customer / MARKER).exists()
        assert subject_cn(env.customer / CERT) == "customer.example.com"

    def test_fails_when_only_the_certificate_is_present(self, env: Env) -> None:
        make_pair(env.customer)
        (env.customer / KEY).unlink()

        result = run(env)

        assert result.returncode != 0
        assert "missing or empty" in result.output
        assert result.nginx_calls == []

    def test_fails_when_only_the_key_is_present(self, env: Env) -> None:
        make_pair(env.customer)
        (env.customer / CERT).unlink()

        result = run(env)

        assert result.returncode != 0
        assert "missing or empty" in result.output
        assert result.nginx_calls == []

    def test_treats_an_empty_file_as_missing(self, env: Env) -> None:
        make_pair(env.customer)
        (env.customer / KEY).write_text("")

        result = run(env)

        assert result.returncode != 0
        assert "missing or empty" in result.output

    def test_fails_when_certificate_and_key_do_not_match(self, env: Env, tmp_path: Path) -> None:
        make_pair(env.customer)
        other = tmp_path / "other"
        make_pair(other)
        (env.customer / KEY).write_bytes((other / KEY).read_bytes())

        result = run(env)

        assert result.returncode != 0
        assert "do not belong together" in result.output
        assert result.nginx_calls == []

    def test_fails_on_a_file_that_is_not_a_certificate(self, env: Env) -> None:
        make_pair(env.customer)
        (env.customer / CERT).write_text("not a certificate\n")

        result = run(env)

        assert result.returncode != 0
        assert "not a readable PEM certificate" in result.output

    def test_fails_on_a_passphrase_protected_key(self, env: Env) -> None:
        make_pair(env.customer)
        encrypted = openssl("pkey", "-in", str(env.customer / KEY), "-aes256",
                            "-passout", "pass:secret")
        (env.customer / KEY).write_bytes(encrypted)

        result = run(env)

        assert result.returncode != 0
        assert "encrypted keys are not supported" in result.output

    def test_warns_but_keeps_a_customer_certificate_expiring_soon(self, env: Env) -> None:
        make_pair(env.customer, days=10)
        before = fingerprint(env.customer / CERT)

        result = run(env)

        assert result.returncode == 0, result.output
        assert "expires soon" in result.output
        assert fingerprint(env.customer / CERT) == before

    def test_warns_but_keeps_an_expired_customer_certificate(self, env: Env) -> None:
        make_expired_pair(env.customer)
        before = fingerprint(env.customer / CERT)

        result = run(env)

        assert result.returncode == 0, result.output
        assert "EXPIRED" in result.output
        assert fingerprint(env.customer / CERT) == before


class TestRotationAndLegacy:

    def test_regenerates_a_generated_certificate_that_is_about_to_expire(self, env: Env) -> None:
        make_pair(env.customer, days=10, cn="old-generated")
        (env.customer / MARKER).write_text(fingerprint(env.customer / CERT) + "\n")
        before = fingerprint(env.customer / CERT)

        result = run(env)

        assert result.returncode == 0, result.output
        assert "regenerating" in result.output
        assert fingerprint(env.customer / CERT) != before
        assert subject_cn(env.customer / CERT) == "saltminer.example.com"

    def test_legacy_constant_matches_the_shipped_legacy_certificate(self) -> None:
        constant = re.search(
            r'LEGACY_SHARED_SPKI_SHA256="([0-9a-f]{64})"', ENTRYPOINT.read_text()
        )
        assert constant is not None
        assert constant.group(1) == spki_sha256_of_cert(LEGACY_CERT)

    def test_replaces_the_legacy_shared_pair_with_a_per_instance_one(self, env: Env, tmp_path: Path) -> None:
        # The retired private key is deliberately not in the repo; any key next
        # to the legacy certificate must still trigger replacement.
        make_pair(tmp_path / "throwaway")
        (env.customer / CERT).write_bytes(LEGACY_CERT.read_bytes())
        (env.customer / KEY).write_bytes((tmp_path / "throwaway" / KEY).read_bytes())

        result = run(env)

        assert result.returncode == 0, result.output
        assert "shared default shipped with earlier SaltMiner" in result.output
        assert spki_sha256_of_cert(env.customer / CERT) != spki_sha256_of_cert(LEGACY_CERT)
        assert (env.customer / MARKER).exists()


class TestConfigAndStartup:

    def test_substitutes_kibana_placeholders_in_the_live_config_only(self, env: Env) -> None:
        result = run(env, KIBANA_URL="http://kb.internal:5601", KIBANA_HOST="kb.internal")

        assert result.returncode == 0, result.output
        live = (env.live / "nginx.conf").read_text()
        assert "proxy_pass         http://kb.internal:5601;" in live
        assert "${KIBANA_URL}" in (env.customer / "nginx.conf").read_text()

    def test_fails_when_kibana_url_is_missing(self, env: Env) -> None:
        result = run(env, KIBANA_URL=None)

        assert result.returncode != 0
        assert "KIBANA_URL environment variable is required" in result.output

    def test_validates_config_before_starting_nginx(self, env: Env) -> None:
        result = run(env)

        assert result.returncode == 0, result.output
        assert result.nginx_calls == ["-t", "-g daemon off;"]

    def test_does_not_start_nginx_when_config_test_fails(self, env: Env) -> None:
        result = run(env, STUB_NGINX_T_RC="1")

        assert result.returncode != 0
        assert "nginx configuration test failed" in result.output
        assert result.nginx_calls == ["-t"]

    def test_creates_the_customer_dir_when_no_mount_is_present(self, env: Env) -> None:
        env.customer.rmdir()

        result = run(env)

        assert result.returncode == 0, result.output
        assert (env.customer / CERT).exists()
