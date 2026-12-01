# SPDX-License-Identifier: LGPL-3.0-or-later
"""APK Signature Scheme v2 signing and v2/v3 verification.

Implements the format documented at
https://source.android.com/docs/security/features/apksigning/v2 and .../v3.

MobiGravity signs output with scheme v2 only. That is accepted by every Android version
from 7.0 (API 24); the pipeline refuses inputs with a lower minSdkVersion because those would
also need a v1 (JAR) signature. The external ``apksigner`` from the Android SDK can be used
instead via :func:`sign_with_apksigner`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import dsa, ec, padding, rsa
from cryptography.x509.oid import NameOID

from .errors import SigningError

APK_SIG_BLOCK_MAGIC = b"APK Sig Block 42"
V2_BLOCK_ID = 0x7109871A
V3_BLOCK_ID = 0xF05368C0
V31_BLOCK_ID = 0x1B93AD61
CHUNK = 1024 * 1024

SIG_RSA_PSS_SHA256 = 0x0101
SIG_RSA_PSS_SHA512 = 0x0102
SIG_RSA_PKCS1_SHA256 = 0x0103
SIG_RSA_PKCS1_SHA512 = 0x0104
SIG_ECDSA_SHA256 = 0x0201
SIG_ECDSA_SHA512 = 0x0202
SIG_DSA_SHA256 = 0x0301

_ALGS = {
    SIG_RSA_PSS_SHA256: ("rsa-pss", hashes.SHA256, "sha256"),
    SIG_RSA_PSS_SHA512: ("rsa-pss", hashes.SHA512, "sha512"),
    SIG_RSA_PKCS1_SHA256: ("rsa-pkcs1", hashes.SHA256, "sha256"),
    SIG_RSA_PKCS1_SHA512: ("rsa-pkcs1", hashes.SHA512, "sha512"),
    SIG_ECDSA_SHA256: ("ecdsa", hashes.SHA256, "sha256"),
    SIG_ECDSA_SHA512: ("ecdsa", hashes.SHA512, "sha512"),
    SIG_DSA_SHA256: ("dsa", hashes.SHA256, "sha256"),
}
# Preference when several signatures are present (strongest first).
_PREFERENCE = [SIG_RSA_PSS_SHA512, SIG_RSA_PKCS1_SHA512, SIG_ECDSA_SHA512,
               SIG_RSA_PSS_SHA256, SIG_RSA_PKCS1_SHA256, SIG_ECDSA_SHA256, SIG_DSA_SHA256]


# ---------------------------------------------------------------------------
# ZIP layout
# ---------------------------------------------------------------------------

@dataclass
class ZipLayout:
    eocd_offset: int
    cd_offset: int
    cd_size: int
    sig_block_offset: int | None   # start of the APK Signing Block, if present
    sig_block: bytes | None        # the whole block


def zip_layout(apk: bytes) -> ZipLayout:
    start = max(0, len(apk) - 22 - 0xFFFF)
    eocd = apk.rfind(b"PK\x05\x06", start)
    if eocd < 0 or len(apk) - eocd < 22:
        raise SigningError("ZIP end of central directory not found")
    cd_size, cd_offset = struct.unpack_from("<II", apk, eocd + 12)
    if cd_offset == 0xFFFFFFFF:
        raise SigningError("ZIP64 APKs are not supported")
    if cd_offset + cd_size != eocd:
        raise SigningError("ZIP central directory is not immediately before its end record")
    sb_off = sb = None
    if cd_offset >= 32 and apk[cd_offset - 16:cd_offset] == APK_SIG_BLOCK_MAGIC:
        (size,) = struct.unpack_from("<Q", apk, cd_offset - 24)
        sb_off = cd_offset - size - 8
        if sb_off < 0 or struct.unpack_from("<Q", apk, sb_off)[0] != size:
            raise SigningError("APK Signing Block is malformed")
        sb = apk[sb_off:cd_offset]
    return ZipLayout(eocd, cd_offset, cd_size, sb_off, sb)


def signing_block_pairs(block: bytes) -> dict[int, bytes]:
    pairs: dict[int, bytes] = {}
    p, end = 8, len(block) - 24
    while p < end:
        (ln,) = struct.unpack_from("<Q", block, p)
        if ln < 4 or p + 8 + ln > end:
            raise SigningError("APK Signing Block entry is malformed")
        (pid,) = struct.unpack_from("<I", block, p + 8)
        pairs[pid] = block[p + 12:p + 8 + ln]
        p += 8 + ln
    return pairs


def _content_digest(apk: bytes, layout: ZipLayout, algo: str) -> bytes:
    entries_end = layout.sig_block_offset if layout.sig_block_offset is not None else layout.cd_offset
    eocd = bytearray(apk[layout.eocd_offset:])
    struct.pack_into("<I", eocd, 16, entries_end)
    sections = [memoryview(apk)[:entries_end],
                memoryview(apk)[layout.cd_offset:layout.cd_offset + layout.cd_size],
                memoryview(bytes(eocd))]
    chunk_digests = []
    for sec in sections:
        for i in range(0, len(sec), CHUNK):
            c = sec[i:i + CHUNK]
            h = hashlib.new(algo)
            h.update(b"\xa5" + struct.pack("<I", len(c)))
            h.update(c)
            chunk_digests.append(h.digest())
    top = hashlib.new(algo)
    top.update(b"\x5a" + struct.pack("<I", len(chunk_digests)))
    for d in chunk_digests:
        top.update(d)
    return top.digest()


# ---------------------------------------------------------------------------
# Length-prefixed helpers
# ---------------------------------------------------------------------------

def _lp(b: bytes) -> bytes:
    return struct.pack("<I", len(b)) + b


def _read_lp(buf: bytes, p: int) -> tuple[bytes, int]:
    if p + 4 > len(buf):
        raise SigningError("truncated signature data")
    (n,) = struct.unpack_from("<I", buf, p)
    if p + 4 + n > len(buf):
        raise SigningError("truncated signature data")
    return buf[p + 4:p + 4 + n], p + 4 + n


def _read_seq(buf: bytes) -> list[bytes]:
    out, p = [], 0
    while p < len(buf):
        item, p = _read_lp(buf, p)
        out.append(item)
    return out


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------

@dataclass
class SigningKey:
    private_key: rsa.RSAPrivateKey
    certificate: x509.Certificate

    @property
    def cert_der(self) -> bytes:
        return self.certificate.public_bytes(serialization.Encoding.DER)

    @property
    def cert_sha256(self) -> str:
        return hashlib.sha256(self.cert_der).hexdigest()


def default_key_dir() -> Path:
    env = os.environ.get("MOBIGRAVITY_KEY_DIR")
    if env:
        return Path(env).expanduser()
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "MobiGravity" / "signing"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "mobigravity" / "signing"


KEY_FILE = "mobigravity-key.pem"
CERT_FILE = "mobigravity-cert.pem"


def generate_key(directory: Path, common_name: str = "MobiGravity local signing key") -> SigningKey:
    directory.mkdir(parents=True, exist_ok=True)
    kp, cp = directory / KEY_FILE, directory / CERT_FILE
    if kp.exists() or cp.exists():
        raise SigningError(f"a signing key already exists in {directory}; refusing to overwrite it",
                           hint="Every update must be signed with the same key. Back it up; "
                                "delete it only if you intend to uninstall and reinstall.")
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "MobiGravity (local)")])
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - _dt.timedelta(days=1))
            .not_valid_after(now + _dt.timedelta(days=365 * 30))
            .sign(key, hashes.SHA256()))
    fd = os.open(kp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    cp.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return SigningKey(key, cert)


def load_key(directory: Path) -> SigningKey:
    kp, cp = directory / KEY_FILE, directory / CERT_FILE
    if not kp.exists() or not cp.exists():
        raise SigningError(f"no signing key in {directory}",
                           hint="Create one with `mobigravity keygen`, or pass --keygen to patch.")
    key = serialization.load_pem_private_key(kp.read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise SigningError("only RSA signing keys are supported by the built-in signer")
    cert = x509.load_pem_x509_certificate(cp.read_bytes())
    if cert.public_key().public_numbers() != key.public_key().public_numbers():
        raise SigningError("signing certificate does not match the private key")
    return SigningKey(key, cert)


# ---------------------------------------------------------------------------
# Signing
# ---------------------------------------------------------------------------

def sign_v2(unsigned_apk: bytes, key: SigningKey) -> bytes:
    """Return a copy of ``unsigned_apk`` with an APK Signature Scheme v2 block inserted."""
    layout = zip_layout(unsigned_apk)
    if layout.sig_block is not None:
        raise SigningError("input to the signer already has an APK Signing Block")
    algo = SIG_RSA_PKCS1_SHA256
    digest = _content_digest(unsigned_apk, layout, "sha256")
    signed_data = (_lp(_lp(struct.pack("<I", algo) + _lp(digest)))
                   + _lp(_lp(key.cert_der))
                   + _lp(b""))
    sig = key.private_key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    pub = key.private_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    signer = _lp(signed_data) + _lp(_lp(struct.pack("<I", algo) + _lp(sig))) + _lp(pub)
    value = _lp(_lp(signer))

    pair = struct.pack("<Q", 4 + len(value)) + struct.pack("<I", V2_BLOCK_ID) + value
    size = len(pair) + 8 + 16
    block = struct.pack("<Q", size) + pair + struct.pack("<Q", size) + APK_SIG_BLOCK_MAGIC

    cd = unsigned_apk[layout.cd_offset:layout.eocd_offset]
    eocd = bytearray(unsigned_apk[layout.eocd_offset:])
    struct.pack_into("<I", eocd, 16, layout.cd_offset + len(block))
    return unsigned_apk[:layout.cd_offset] + block + cd + bytes(eocd)


def find_apksigner() -> str | None:
    found = shutil.which("apksigner")
    if found:
        return found
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(var)
        if not root:
            continue
        bt = Path(root) / "build-tools"
        if bt.is_dir():
            for d in sorted(bt.iterdir(), reverse=True):
                cand = d / ("apksigner.bat" if os.name == "nt" else "apksigner")
                if cand.exists():
                    return str(cand)
    return None


def sign_with_apksigner(unsigned_apk: bytes, key: SigningKey, min_sdk: int | None) -> bytes:
    tool = find_apksigner()
    if not tool:
        raise SigningError("apksigner not found",
                           hint="Install Android SDK build-tools and set ANDROID_HOME, "
                                "or use the built-in signer (--signer builtin).")
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        (t / "in.apk").write_bytes(unsigned_apk)
        fd = os.open(t / "key.pk8", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key.private_key.private_bytes(serialization.Encoding.DER,
                                                  serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
        (t / "cert.der").write_bytes(key.cert_der)
        cmd = [tool, "sign", "--key", str(t / "key.pk8"), "--cert", str(t / "cert.der"),
               "--out", str(t / "out.apk")]
        if min_sdk:
            cmd += ["--min-sdk-version", str(min_sdk)]
        cmd.append(str(t / "in.apk"))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise SigningError(f"apksigner failed: {r.stderr.strip() or r.stdout.strip()}")
        return (t / "out.apk").read_bytes()


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

@dataclass
class SignerInfo:
    scheme: int                # 2 or 3
    certificates: list[x509.Certificate]
    algorithms: list[int]
    min_sdk: int | None = None
    max_sdk: int | None = None

    @property
    def cert_sha256(self) -> str:
        return hashlib.sha256(self.certificates[0].public_bytes(serialization.Encoding.DER)).hexdigest()


@dataclass
class VerifyResult:
    v2: list[SignerInfo]
    v3: list[SignerInfo]
    has_v1_files: bool
    v31_present: bool

    @property
    def signed(self) -> bool:
        return bool(self.v2 or self.v3)

    @property
    def cert_sha256s(self) -> list[str]:
        seen: list[str] = []
        for s in self.v3 + self.v2:
            if s.cert_sha256 not in seen:
                seen.append(s.cert_sha256)
        return seen


def _verify_sig(pub_der: bytes, alg: int, sig: bytes, data: bytes) -> None:
    kind, h, _ = _ALGS[alg]
    pub = serialization.load_der_public_key(pub_der)
    try:
        if kind == "rsa-pkcs1" and isinstance(pub, rsa.RSAPublicKey):
            pub.verify(sig, data, padding.PKCS1v15(), h())
        elif kind == "rsa-pss" and isinstance(pub, rsa.RSAPublicKey):
            pub.verify(sig, data, padding.PSS(padding.MGF1(h()), h().digest_size), h())
        elif kind == "ecdsa" and isinstance(pub, ec.EllipticCurvePublicKey):
            pub.verify(sig, data, ec.ECDSA(h()))
        elif kind == "dsa" and isinstance(pub, dsa.DSAPublicKey):
            pub.verify(sig, data, h())
        else:
            raise SigningError(f"public key type does not match signature algorithm {alg:#x}")
    except InvalidSignature:
        raise SigningError("signature does not verify (APK was modified after signing?)") from None


def _verify_signer(apk: bytes, layout: ZipLayout, signer: bytes, scheme: int) -> SignerInfo:
    p = 0
    signed_data, p = _read_lp(signer, p)
    min_sdk = max_sdk = None
    if scheme == 3:
        min_sdk, max_sdk = struct.unpack_from("<II", signer, p)
        p += 8
    sigs_raw, p = _read_lp(signer, p)
    pub_der, p = _read_lp(signer, p)

    sigs = {}
    for s in _read_seq(sigs_raw):
        (alg,) = struct.unpack_from("<I", s, 0)
        val, _ = _read_lp(s, 4)
        sigs[alg] = val
    usable = [a for a in _PREFERENCE if a in sigs]
    if not usable:
        raise SigningError("no supported signature algorithm "
                           f"(found {', '.join(hex(a) for a in sigs) or 'none'})")
    alg = usable[0]
    _verify_sig(pub_der, alg, sigs[alg], signed_data)

    q = 0
    digests_raw, q = _read_lp(signed_data, q)
    certs_raw, q = _read_lp(signed_data, q)
    digests = {}
    for d in _read_seq(digests_raw):
        (dalg,) = struct.unpack_from("<I", d, 0)
        digests[dalg], _ = _read_lp(d, 4)
    if sorted(digests) != sorted(sigs):
        raise SigningError("signature and digest algorithm lists differ")
    certs = [x509.load_der_x509_certificate(c) for c in _read_seq(certs_raw)]
    if not certs:
        raise SigningError("signer has no certificate")
    cert_pub = certs[0].public_key().public_bytes(serialization.Encoding.DER,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo)
    if cert_pub != pub_der:
        raise SigningError("signer public key does not match its certificate")
    if scheme == 3:
        sd_min, sd_max = struct.unpack_from("<II", signed_data, q)
        if (sd_min, sd_max) != (min_sdk, max_sdk):
            raise SigningError("v3 signer SDK range mismatch")

    actual = _content_digest(apk, layout, _ALGS[alg][2])
    if actual != digests[alg]:
        raise SigningError("APK contents do not match the signed digest (file was modified)")
    return SignerInfo(scheme, certs, sorted(sigs), min_sdk, max_sdk)


def verify(apk: bytes) -> VerifyResult:
    """Verify every v2/v3 signer. Raises :class:`SigningError` on any failure."""
    import io
    import zipfile

    layout = zip_layout(apk)
    with zipfile.ZipFile(io.BytesIO(apk)) as z:
        v1 = any(n.startswith("META-INF/") and n.upper().endswith((".SF", ".RSA", ".DSA", ".EC"))
                 for n in z.namelist())
    if layout.sig_block is None:
        return VerifyResult([], [], v1, False)
    pairs = signing_block_pairs(layout.sig_block)
    res = VerifyResult([], [], v1, V31_BLOCK_ID in pairs)
    for block_id, scheme, out in ((V2_BLOCK_ID, 2, res.v2), (V3_BLOCK_ID, 3, res.v3)):
        if block_id in pairs:
            signers = _read_seq(_read_lp(pairs[block_id], 0)[0])
            if not signers:
                raise SigningError(f"v{scheme} block has no signers")
            for s in signers:
                out.append(_verify_signer(apk, layout, s, scheme))
    return res
