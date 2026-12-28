"""Adresse sécurisée (HTTPS) pour le téléphone du Studio photo.

Les navigateurs n'autorisent la caméra en direct (photo prise toute seule quand la pièce ne bouge plus) que sur
une page sécurisée. Le logiciel ouvre donc, en plus de l'adresse habituelle, la même adresse en HTTPS sur le
port suivant, avec un certificat créé sur ce PC (le téléphone demande une fois « continuer quand même »).
"""

from __future__ import annotations

import datetime
import ipaddress
import logging
import threading
from pathlib import Path

journal = logging.getLogger("stock.https")


def certificat(dossier: Path) -> tuple[Path, Path]:
    """Certificat de ce PC (créé une fois, gardé dans le dossier des données)."""
    dossier = Path(dossier) / "https"
    cert, cle = dossier / "studio.crt", dossier / "studio.key"
    if cert.is_file() and cle.is_file():
        return cert, cle
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    from .reseau import adresses_locales
    dossier.mkdir(parents=True, exist_ok=True)
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stock Mac")])
    noms = [x509.DNSName("localhost")]
    for ip in set(adresses_locales() + ["127.0.0.1"]):
        try:
            noms.append(x509.IPAddress(ipaddress.ip_address(ip)))
        except ValueError:
            pass
    maintenant = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(maintenant - datetime.timedelta(days=1))
         .not_valid_after(maintenant + datetime.timedelta(days=3650))
         .add_extension(x509.SubjectAlternativeName(noms), critical=False).sign(k, hashes.SHA256()))
    cle.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                    serialization.NoEncryption()))
    cert.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return cert, cle


def demarrer(app, port: int, dossier: Path) -> threading.Thread | None:
    """Serveur HTTPS (même logiciel, même base) sur `port`. Un échec ne gêne jamais le reste du logiciel."""
    try:
        from werkzeug.serving import make_server
        cert, cle = certificat(dossier)
        serveur = make_server("0.0.0.0", port, app, threaded=True, ssl_context=(str(cert), str(cle)))
    except Exception:  # noqa: BLE001
        journal.exception("Adresse sécurisée du Studio photo indisponible")
        return None
    t = threading.Thread(target=serveur.serve_forever, daemon=True, name="serveur-https")
    t.start()
    return t
