"""A secure (https) address for the iPhone version of the phone app.

    An iPhone runs the phone app as a web app from this PC (src/mobile/web, opened in Safari). For it to open
and play saved CDs with no PC and no internet, Safari needs a service worker, and Safari only allows
one on an https address. So this PC makes its own small certificate authority ("Otome CD Collection
on <PC>") once, and from it a certificate for its home-network addresses. Each iPhone installs the
authority once (Settings › Profile Downloaded, then General › About › Certificate Trust Settings);
after that the PC's https address is trusted. When the PC's address changes, a new certificate is
made from the same authority, so the iPhone needs nothing new.

Files live in data/mobile_tls/. The authority's private key never leaves this PC.
"""
import datetime
import ipaddress
import os
import socket
import ssl
import threading

from core import db

FOLDER = os.path.join(db.DATA_DIR, "mobile_tls")
CA_KEY, CA_CERT = os.path.join(FOLDER, "ca.key"), os.path.join(FOLDER, "ca.crt")
KEY, CERT = os.path.join(FOLDER, "server.key"), os.path.join(FOLDER, "server.crt")
SERVER_DAYS = 397           # Apple's limit for server certificates is 398 days
RENEW_DAYS = 30
_lock = threading.Lock()


INSTALL = {"state": None, "error": None}     # None | "installing" | "done" | "failed"


def available():
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:
        return False


def install():
    """Get the 'cryptography' package by itself, so nobody has to type pip: the app's own Python installs
    it (into the user's folder when Windows won't allow the main one). True when it's there afterwards."""
    if available():
        return True
    import importlib
    import subprocess
    import sys
    INSTALL.update(state="installing", error=None)
    base = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "cryptography>=41"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    err = ""
    for extra in ([], ["--user"]):
        try:
            r = subprocess.run(base + extra, capture_output=True, text=True, timeout=600, creationflags=flags)
        except (OSError, subprocess.SubprocessError) as e:
            err = str(e)
            continue
        if r.returncode == 0:
            importlib.invalidate_caches()
            if extra:                     # a --user install lands in a folder this Python may not have looked in yet
                import site
                site.addsitedir(site.getusersitepackages())
            if available():
                INSTALL.update(state="done", error=None)
                return True
        err = (r.stderr or r.stdout or "").strip()[-400:]
    INSTALL.update(state="failed", error=err or "pip didn't finish")
    return False


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _write(path, data, private=False):
    os.makedirs(FOLDER, exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    if private:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _ca():
    """The authority's key and certificate, made the first time."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    if os.path.isfile(CA_KEY) and os.path.isfile(CA_CERT):
        with open(CA_KEY, "rb") as f:
            key = serialization.load_pem_private_key(f.read(), None)
        with open(CA_CERT, "rb") as f:
            return key, x509.load_pem_x509_certificate(f.read())
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Otome CD Collection on {socket.gethostname()}"[:64]),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Otome CD Collection")])
    now = _now()
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                         content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    _write(CA_KEY, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()), private=True)
    _write(CA_CERT, cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def local_name():
    """This PC's name on the home network (Bonjour/mDNS, which iPhones look up by themselves). The iPhone
    version is opened at this name rather than an IP address: a web app's saved data belongs to the exact
    address it came from, and a router can hand the PC a new IP address."""
    name = socket.gethostname().split(".")[0].strip().lower()
    return f"{name}.local" if name else None


def _names(addresses):
    return sorted({"127.0.0.1", *[a for a in addresses if a]})


def _current():
    """(addresses, expires) of the server certificate on disk, or None."""
    from cryptography import x509
    if not (os.path.isfile(CERT) and os.path.isfile(KEY)):
        return None
    try:
        with open(CERT, "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        ips = sorted(str(i) for i in san.get_values_for_type(x509.IPAddress))
        local = next((d for d in san.get_values_for_type(x509.DNSName) if d.endswith(".local")), None)
        return ips, cert.not_valid_after_utc, local
    except Exception:
        return None


def ensure(addresses):
    """A server certificate for these addresses (made again when they change or it nears its end).
    Returns True when a new one was written."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    want = _names(addresses)
    with _lock:
        ca_key, ca_cert = _ca()
        cur = _current()
        if cur and cur[0] == want and cur[2] == local_name() and cur[1] - _now() > datetime.timedelta(days=RENEW_DAYS):
            return False
        key = ec.generate_private_key(ec.SECP256R1())
        now = _now()
        alt = [x509.IPAddress(ipaddress.ip_address(a)) for a in want] + [x509.DNSName("localhost")]
        if local_name():
            alt.append(x509.DNSName(local_name()))
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, want[-1])]))
                .issuer_name(ca_cert.subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=SERVER_DAYS))
                .add_extension(x509.SubjectAlternativeName(alt), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, key_cert_sign=False,
                                             crl_sign=False, content_commitment=False, data_encipherment=False,
                                             key_agreement=False, encipher_only=False, decipher_only=False),
                               critical=True)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
                .sign(ca_key, hashes.SHA256()))
        _write(KEY, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()), private=True)
        _write(CERT, cert.public_bytes(serialization.Encoding.PEM) + ca_cert.public_bytes(serialization.Encoding.PEM))
        return True


def context(addresses):
    """An ssl context for the https listener, with a certificate for these addresses."""
    ensure(addresses)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(CERT, KEY)
    return ctx


def reload(ctx, addresses):
    """The PC's address changed: a new certificate, used from the next connection on."""
    if ensure(addresses):
        ctx.load_cert_chain(CERT, KEY)
        return True
    return False


def ca_pem():
    """The authority's certificate, for an iPhone to install (made the first time it's asked for)."""
    with _lock:
        _ca()
    with open(CA_CERT, "rb") as f:
        return f.read()


def ca_name():
    from cryptography.x509.oid import NameOID
    with _lock:
        _, cert = _ca()
    return cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
