"""TLS credentials for the operator console."""
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory

from .file_lock import file_lock


def tls_context(config_path, config, bind):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    if config.tls_cert_file is not None:
        try:
            context.load_cert_chain(config.tls_cert_file, config.tls_key_file, password="")
        except OSError as error:
            raise ValueError(f"Impossibile caricare tls_cert_file e tls_key_file: {error}") from error
        return context

    directory = config_path.resolve().with_suffix(".tls")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(directory.with_suffix(".tls.lock")):
        if not directory.exists():
            generate_certificate(directory, bind, config.web_hostname)
        try:
            context.load_cert_chain(directory / "cert.pem", directory / "key.pem", password="")
        except OSError as error:
            raise ValueError(f"Impossibile caricare il certificato HTTPS in {directory}: {error}") from error
    return context


def generate_certificate(directory, bind, hostname):
    names = ["DNS:localhost", "IP:127.0.0.1", "IP:::1"]
    bind_ip = bind.compressed.split("%")[0]
    if not bind.is_unspecified and bind_ip not in {"127.0.0.1", "::1"}:
        names.append(f"IP:{bind_ip}")
    if hostname and hostname != "localhost":
        names.append(f"DNS:{hostname}")

    with TemporaryDirectory(dir=directory.parent) as temporary:
        files = Path(temporary) / "tls"
        files.mkdir(mode=0o700)
        try:
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
                 "-days", "365", "-subj", "/CN=RescueTrack",
                 "-addext", "subjectAltName=" + ",".join(names),
                 "-addext", "basicConstraints=critical,CA:FALSE",
                 "-addext", "extendedKeyUsage=serverAuth",
                 "-keyout", str(files / "key.pem"), "-out", str(files / "cert.pem")],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            )
        except FileNotFoundError as error:
            raise ValueError("Installa openssl per generare il certificato HTTPS autofirmato.") from error
        except subprocess.CalledProcessError as error:
            raise ValueError(f"Generazione del certificato HTTPS non riuscita: {error.stderr.strip()}") from error
        (files / "key.pem").chmod(0o600)
        files.rename(directory)
