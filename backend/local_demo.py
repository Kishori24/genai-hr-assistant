"""Run an isolated Orgix demo on Windows. Never imported by the web application."""

import hashlib
import os
import secrets
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
MODEL = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
RUNTIME = "9a8982de3ffebe64bb274a4188f32a8b550306cdf564eb93fa49e877a40ba3cd"
ASSETS = {
    "runtime.zip": (
        RUNTIME,
        "https://github.com/ggml-org/llama.cpp/releases/download/b13649/llama-b13649-bin-win-cpu-x64.zip",
    ),
    "qwen.gguf": (
        MODEL,
        "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf",
    ),
}


def prepare(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, (digest, url) in ASSETS.items():
        target = directory / name
        if not target.exists():
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as output:
                with httpx.stream(
                    "GET", url, follow_redirects=True, timeout=120, trust_env=False
                ) as response:
                    response.raise_for_status()
                    for chunk in response.iter_bytes():
                        output.write(chunk)
            Path(output.name).rename(target)
        with target.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise SystemExit(f"Checksum failed for {name}. Refusing to launch.")


def main():
    if sys.platform != "win32":
        raise SystemExit(
            "This launcher requires 64-bit Windows and Python 3.11 or later."
        )
    directory = Path(os.environ["LOCALAPPDATA"]) / "Orgix" / "LocalAI"
    prepare(directory)
    token = secrets.token_urlsafe(40)
    env = {
        k: os.environ[k]
        for k in (
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "LOCALAPPDATA",
            "USERPROFILE",
            "APPDATA",
            "PATH",
        )
        if k in os.environ
    }
    with tempfile.TemporaryDirectory(prefix="orgix-demo-") as folder:
        with zipfile.ZipFile(directory / "runtime.zip") as archive:
            archive.extractall(folder)
        command = [
            str(Path(folder) / "llama-server.exe"),
            "-m",
            str(directory / "qwen.gguf"),
            "--host",
            "127.0.0.1",
            "--port",
            "18081",
            "--alias",
            "orgix-local",
            "--offline",
            "--no-webui",
            "--no-ui-mcp-proxy",
            "--no-slots",
            "--parallel",
            "1",
            "-t",
            "2",
            "-c",
            "4096",
            "--jinja",
        ]
        server = subprocess.Popen(
            command,
            cwd=folder,
            env=dict(env, LLAMA_API_KEY=token),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            with httpx.Client(trust_env=False, timeout=2) as client:
                for _ in range(120):
                    if server.poll() is not None:
                        raise SystemExit(
                            "Local inference failed to start. Check port 18081 and CPU support."
                        )
                    try:
                        if (
                            client.get("http://127.0.0.1:18081/health").status_code
                            == 200
                        ):
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.5)
                else:
                    raise SystemExit("Local inference timed out.")
                url = "http://127.0.0.1:18081/v1/models"
                if (
                    server.poll() is not None
                    or client.get(url).status_code != 401
                    or client.get(
                        url, headers={"Authorization": "Bearer " + token}
                    ).status_code
                    != 200
                ):
                    raise SystemExit("Local inference authentication check failed.")
            env.update(
                ENVIRONMENT="development",
                LLM_PROVIDER="local",
                LLM_MODEL="orgix-local",
                LOCAL_AI_TOKEN=token,
                JWT_SECRET_KEY=secrets.token_urlsafe(48),
                DATABASE_URL="sqlite:///" + (Path(folder) / "demo.db").as_posix(),
                CORS_ORIGINS='["http://127.0.0.1:4174"]',
                EMAIL_PROVIDER="auto",
                FRONTEND_URL="http://127.0.0.1:4174",
            )
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=ROOT,
                env=env,
                check=True,
            )
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8012",
                    "--no-access-log",
                ],
                cwd=ROOT,
                env=env,
                check=True,
            )
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped local Orgix demo.")
