"""Complete Miyagi's incomplete HTTPS chain in a temporary directory on Linux."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import ssl
import subprocess
import sys

HOST = 'https://suisan-navi.pref.miyagi.jp/'
# Issued by Sectigo Root R46. http://crt.sectigo.com/SectigoPublicServerAuthenticationCAOVR36.crt
ISSUER = Path(__file__).resolve().parents[1] / 'data/sectigo-ov-r36.pem'
FINGERPRINT = '6542d176bed50f193c0ce297ae44ecd8a0a86bec2ede682769344059b4e78530'
_bundle = None


def verified_bundle(folder, roots):
    # Check both the known public intermediate and its chain to an existing root.
    pem = ISSUER.read_bytes()
    if sha256(ssl.PEM_cert_to_DER_cert(pem.decode())).hexdigest() != FINGERPRINT:
        raise ValueError('unexpected issuer')
    subprocess.run(['openssl','verify','-CAfile',str(roots),str(ISSUER)],
                   check=True,stdout=subprocess.DEVNULL,timeout=10)
    bundle = folder/'miyagi-chain.pem'
    bundle.write_bytes(roots.read_bytes()+b'\n'+pem)
    return bundle


@contextmanager
def chain(folder):
    global _bundle
    try:
        if sys.platform.startswith('linux'):
            try:
                import certifi
                _bundle = verified_bundle(folder, Path(certifi.where()))
            except (ImportError,OSError,ValueError,subprocess.SubprocessError):
                print('Miyagi intermediate unavailable, using system trust only')
        yield
    finally:
        _bundle = None


def options(url):
    if _bundle and url.startswith(HOST):
        return ['--cacert', str(_bundle), '--proto', '=https']
    return []
