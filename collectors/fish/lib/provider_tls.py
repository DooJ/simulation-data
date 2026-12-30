"""Complete two incomplete HTTPS chains in a temporary directory on Linux."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import ssl
import subprocess
import sys
from urllib.parse import urlsplit

DATA = Path(__file__).resolve().parents[1] / 'data'
# Public intermediates signed by Sectigo Root R46, obtained from each site certificate's issuer URI.
ISSUERS = {
    # http://crt.sectigo.com/SectigoPublicServerAuthenticationCAOVR36.crt
    'suisan-navi.pref.miyagi.jp': ('sectigo-ov-r36.pem',
        '6542d176bed50f193c0ce297ae44ecd8a0a86bec2ede682769344059b4e78530'),
    # http://crt.sectigo.com/GoGetSSLRSADVSSLCA2.crt
    'www.dinak.co.kr': ('gogetssl-dv-ca2.pem',
        'b5286796dadf16521de41772ab2fdb5818729971b5274721146c6e8172befe07')
}
_bundles = {}


def verified_bundle(host, folder, roots):
    # Check both the known public intermediate and its chain to an existing root.
    name, expected = ISSUERS[host]
    issuer = DATA/name
    pem = issuer.read_bytes()
    if sha256(ssl.PEM_cert_to_DER_cert(pem.decode())).hexdigest()!=expected:
        raise ValueError('unexpected issuer')
    subprocess.run(['openssl','verify','-CAfile',str(roots),str(issuer)],
                   check=True,stdout=subprocess.DEVNULL,timeout=10)
    bundle = folder/name
    bundle.write_bytes(roots.read_bytes()+b'\n'+pem)
    return bundle


@contextmanager
def chain(folder):
    try:
        if sys.platform.startswith('linux'):
            for host in ISSUERS:
                try:
                    import certifi
                    _bundles[host] = verified_bundle(host, folder, Path(certifi.where()))
                except (ImportError,OSError,ValueError,subprocess.SubprocessError):
                    print(host, 'intermediate unavailable, using system trust only')
        yield
    finally:
        _bundles.clear()


def options(url):
    target = urlsplit(url)
    if target.scheme=='https' and target.netloc in _bundles:
        return ['--cacert', str(_bundles[target.netloc]), '--proto', '=https']
    return []
