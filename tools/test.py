"""Run the application suite on a disposable PG17 with no host ports, secrets or external network."""

import subprocess
import time
import uuid


def run(*args, **opts):
    return subprocess.run(["docker", *args], check=True, **opts)


if __name__ == "__main__":
    name = "celine-test-" + uuid.uuid4().hex[:12]
    run("build", "-t", "celine-world:test", ".")
    run(
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "--network",
        "none",
        "-e",
        "POSTGRES_HOST_AUTH_METHOD=trust",
        "-e",
        "POSTGRES_DB=celine_test",
        "postgres:17-bookworm",
        stdout=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            probe = subprocess.run(
                ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                capture_output=True,
            )
            if probe.returncode == 0:
                break
            time.sleep(1)
        application = (
            "run",
            "--rm",
            "--network",
            "container:" + name,
            "-e",
            "CELINE_TEST_URL=postgresql://postgres@127.0.0.1/celine_test",
            "celine-world:test",
            "python",
            "-m",
        )
        run(*application, "unittest", "discover", "-v")
        run(*application, "tests.restart_fixture", "prepare")
        run(*application, "tests.restart_fixture", "recover")
        run(*application, "tests.behavioral_evaluation", "--counterfactual")
        run(*application, "tests.behavioral_evaluation", "--institutional-counterfactual", "--seed", "17")
    finally:
        run("stop", name, stdout=subprocess.DEVNULL)
