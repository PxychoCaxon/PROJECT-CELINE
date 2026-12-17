"""Exercise the shipped database without Discord, a model, or a GPU."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
SMOKE = """
import asyncio
import hashlib
import asyncpg
from pathlib import Path
from celine.db import open_pool, migrate

async def main():
    pool = await open_pool()
    async with pool:
        await migrate(pool)
        async with pool.acquire() as c:
            assert await c.fetchval("SELECT current_database()") == "celine_world"
            assert await c.fetchval("SELECT current_user") == "celine_world"
            assert await c.fetchval(
                "SELECT NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls) "
                "FROM pg_roles WHERE rolname=current_user"
            )
            assert await c.fetchval("SELECT count(*) FROM celine_migration") == len(list(Path("migrations").glob("*.sql")))
            await c.execute("CREATE TABLE IF NOT EXISTS deployment_smoke(id integer PRIMARY KEY)")
            if MODE == "prepare":
                await c.execute("INSERT INTO deployment_smoke VALUES (797)")
            else:
                assert await c.fetchval("SELECT id FROM deployment_smoke") == 797
        assert not Path("/run/celine-db-admin/password").exists()
        try:
            bad = await asyncpg.connect(host="postgres", database="celine_world",
                                        user="celine_world", password="deliberately-invalid", timeout=5)
        except asyncpg.InvalidPasswordError:
            pass
        else:
            await bad.close()
            raise AssertionError("incorrect password was accepted")
        print("credential-sha256=" + hashlib.sha256(Path("/run/celine-db/password").read_bytes()).hexdigest())

asyncio.run(main())
"""


def main():
    project = "celine-db-test-" + uuid.uuid4().hex[:12]
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CELINE_", "COMPOSE_", "DISCORD_"))
           and k not in {"DATABASE_URL", "MODEL_TIMEOUT"}}
    env.update(DISCORD_BOT_TOKEN="test-only", CELINE_ALLOWED_USER_ID="1",
               CELINE_LLM_URL="http://unused.invalid/v1", MODEL_TIMEOUT="45",
               CELINE_DB_MODE="bundled", DATABASE_URL="", CELINE_DB_NETWORK="")
    with tempfile.TemporaryDirectory() as directory:
        env_file = Path(directory) / "empty.env"
        env_file.touch()
        test_image = project + ":local"
        override = Path(directory) / "test.yml"
        override.write_text("services:\n  celine-discord-gateway:\n    image: " + test_image + "\n", encoding="utf-8")
        external_test = Path(directory) / "existing-login.yml"
        external_test.write_text(
            "volumes:\n  db-login-legacy:\n    name: " + project + "_db-login\n", encoding="utf-8"
        )
        base = ["docker", "compose", "--project-name", project, "--env-file",
                str(env_file), "-f", "docker-compose.yml"]

        def run(*args, overlay=(), mode="bundled", capture=False, test=False, options=None):
            command = base[:]
            for file in overlay:
                command += ["-f", file]
            if test:
                command += ["-f", str(override)]
            return subprocess.run(command + list(args), cwd=ROOT, check=True,
                                  env={**env, "CELINE_DB_MODE": mode, **(options or {})},
                                  text=True, stdout=subprocess.PIPE if capture else None)

        def config(*overlay, mode="bundled", options=None):
            return json.loads(run("config", "--format", "json",
                                  overlay=overlay, mode=mode, capture=True, options=options).stdout)

        for overlay in ((), ("compose.voice.yml",)):
            cfg = config(*overlay)
            services = cfg["services"]
            assert not services["postgres"].get("ports")
            assert cfg["networks"]["database"]["internal"]
            assert services["postgres"]["depends_on"]["db-bootstrap"]["condition"] == "service_completed_successfully"
            assert services["celine-discord-gateway"]["depends_on"]["postgres"]["condition"] == "service_healthy"
            assert all(v["target"] != "/run/celine-db-admin" for v in services["celine-discord-gateway"]["volumes"])
        for overlay in (("compose.external-db.yml",),
                        ("compose.external-db.yml", "compose.voice.yml")):
            cfg = config(*overlay, mode="external")
            gateway = cfg["services"]["celine-discord-gateway"]
            assert not gateway.get("depends_on")
            assert gateway["environment"]["CELINE_DB_DEPLOYMENT"] == "external"
            assert cfg["networks"]["database"]["external"]
            assert cfg["volumes"]["db-login-legacy"]["external"]
            assert next(v for v in gateway["volumes"] if v["target"] == "/run/celine-db")["source"] == "db-login-legacy"
            for name in ("postgres", "db-bootstrap"):
                assert name not in cfg["services"] or "bundled-db-disabled" in cfg["services"][name]["profiles"]
        hosted = {
            "CELINE_LLM_URL": "",
            "CELINE_LLM_PROVIDER": "google",
            "CELINE_MODEL": "fixture",
            "CELINE_LLM_API_KEY": "not-a-real-api-key",
            "CELINE_READING_API_KEY": "not-a-real-reading-key",
            "CELINE_INFERENCE_DAILY_USD": "0.16",
            "CELINE_INFERENCE_MONTHLY_USD": "5",
            "CELINE_INFERENCE_ROUTES": json.dumps(
                {"primary": {"context_tokens": 131072, "input_usd_per_million": 0.25, "output_usd_per_million": 1.5}}
            ),
        }
        services = config(options=hosted)["services"]
        gateway = services["celine-discord-gateway"]
        assert all(gateway["environment"].get(key, "") == value for key, value in hosted.items())
        assert "gpus" not in gateway and "devices" not in gateway
        for name, service in services.items():
            if name != "celine-discord-gateway":
                assert not set(hosted) & service.get("environment", {}).keys()

        try:
            run("up", "-d", "--wait", "--wait-timeout", "180", "postgres", test=True)
            run("build", "celine-discord-gateway", test=True)

            def smoke(mode, *, external=False):
                result = run("run", "--rm", "--no-deps", "celine-discord-gateway",
                             "python", "-c", "MODE=" + repr(mode) + "\n" + SMOKE,
                             capture=True, test=True,
                             mode="external" if external else "bundled",
                             overlay=("compose.external-db.yml", external_test) if external else (),
                             options={"CELINE_DB_NETWORK": project + "_database"} if external else None)
                return next(line for line in result.stdout.splitlines()
                            if line.startswith("credential-sha256="))

            before = smoke("prepare")
            run("down", test=True)
            run("up", "-d", "--wait", "--wait-timeout", "180", "postgres", test=True)
            assert smoke("recover") == before
            assert smoke("recover", external=True) == before
            print("Bundled database and external database reuse checks passed.")
        finally:
            try:
                run("down", "-v", "--remove-orphans", test=True)
            finally:
                subprocess.run(["docker", "image", "rm", test_image], check=False)


if __name__ == "__main__":
    main()
