"""Provision the isolated application login on the verified existing Docker installation."""

import argparse
import base64
import hashlib
import hmac
import secrets
import subprocess


def docker(*args, data=None):
    proc = subprocess.run(["docker", *args], input=data, text=True, capture_output=True)
    if proc.returncode:
        # Neither SQL input nor diagnostics containing authentication data belong in the log.
        raise SystemExit(
            "Docker/SQL operation failed (" + args[0] + "). Existing credentials were preserved."
        )
    return proc.stdout.strip()


def main(container):
    psql = [
        "exec",
        "-i",
        container,
        "sh",
        "-ec",
        'exec psql -X -qAtw -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres',
    ]
    role = docker(*psql, data="SELECT count(*) FROM pg_roles WHERE rolname='celine_world';")
    database = docker(*psql, data="SELECT count(*) FROM pg_database WHERE datname='celine_world';")
    if role != "0" or database != "0":
        raise SystemExit(
            "Dedicated role or database already exists. Use its existing login or configure DATABASE_URL."
        )
    # Refuse to overwrite an existing volume secret. Only the salted verifier is passed to SQL.
    password = secrets.token_urlsafe(48)
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 4096)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")

    def b64(raw):
        return base64.b64encode(raw).decode("ascii")

    verifier = f"SCRAM-SHA-256$4096:{b64(salt)}${b64(stored)}:{b64(server)}"
    docker("volume", "create", "celine_world_db_login")
    docker(
        "run",
        "--rm",
        "-i",
        "--network",
        "none",
        "-v",
        "celine_world_db_login:/login",
        "python:3.12-slim",
        "python",
        "-c",
        "import os,sys; fd=os.open('/login/password',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o400); "
        "os.fchown(fd,65532,65532); os.write(fd,sys.stdin.buffer.read()); os.close(fd)",
        data=password,
    )
    docker(
        *psql,
        data=f"CREATE ROLE celine_world LOGIN PASSWORD '{verifier}' NOSUPERUSER NOCREATEDB NOCREATEROLE;",
    )
    docker(*psql, data="CREATE DATABASE celine_world OWNER celine_world;")
    docker(*psql, data="REVOKE ALL ON DATABASE celine_world FROM PUBLIC;")
    print(
        "Provisioned celine_world on the existing PostgreSQL instance. Login stored in celine_world_db_login."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--container", default="postgres")
    main(parser.parse_args().container)
