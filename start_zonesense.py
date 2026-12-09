"""Install the pinned local runtime and launch ZoneSense from this folder."""

from __future__ import annotations

import os
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ROOT / "requirements.txt"
WHEELS = ROOT / "wheels" / "win-x64-py312"
CHECK_RUNTIME = """
from importlib.metadata import version
from pathlib import Path
for line in Path('requirements.txt').read_text().splitlines():
    if line and not line.startswith('#'):
        package, expected = line.split('==')
        if version(package) != expected:
            raise SystemExit(1)
import flask, sqlalchemy, dotenv, waitress
"""
CHECK_APP = """
from zonesense.app import create_app
app = create_app({'TESTING': True, 'DATABASE_URL': 'sqlite:///:memory:',
                  'ENABLE_SIMULATOR': False, 'SEED_INITIAL_DATA': True,
                  'HVAC_ADAPTER_MODE': 'simulated'})
with app.test_client() as client:
    assert client.get('/').status_code == 200
    assert client.get('/api/health').status_code == 200
    assert client.post('/api/auth/login', json={'username': 'resident', 'password': 'resident123'}).status_code == 200
    forecast = client.get('/api/zones/Z02/forecast/co2').get_json()
    assert forecast['status'] == 'ready' and len(forecast['points']) == 5
print('ZoneSense, demo login and local forecasting are ready.')
"""


def usable(executable: Path, env: dict[str, str]) -> bool:
    if not executable.is_file():
        return False
    try:
        result = subprocess.run(
            [str(executable), "-c", CHECK_RUNTIME], check=False, cwd=ROOT, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def choose_runtime(env: dict[str, str]) -> Path:
    target = ROOT / (".venv-win" if os.name == "nt" else ".venv-local")
    python = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if usable(python, env):
        return python

    print("Installing the pinned ZoneSense dependencies...", flush=True)
    subprocess.run([sys.executable, "-m", "venv", str(target)], cwd=ROOT, env=env, check=True)
    pip = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input"]
    if WHEELS.is_dir() and sysconfig.get_platform() == "win-amd64" and sys.version_info[:2] == (3, 12):
        pip.extend(["--no-index", "--find-links", str(WHEELS)])
    subprocess.run([*pip, "-r", str(REQUIREMENTS)], cwd=ROOT, env=env, check=True)
    if not usable(python, env):
        raise RuntimeError("The installed Python dependencies did not match requirements.txt.")
    return python


def main() -> int:
    if sys.version_info < (3, 11):  # noqa: UP036 - show a useful error on older Python
        print("ZoneSense requires Python 3.11 or newer. Python 3.12 is recommended.", file=sys.stderr)
        return 1

    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    try:
        python = choose_runtime(env)
        command = ["-c", CHECK_APP] if "--check" in sys.argv[1:] else [str(ROOT / "run.py")]
        return subprocess.call([str(python), *command], cwd=ROOT, env=env)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Could not start ZoneSense: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
