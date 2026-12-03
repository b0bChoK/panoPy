from __future__ import annotations

import ssl

import requests
from requests.adapters import HTTPAdapter
import truststore


class SystemTrustAdapter(HTTPAdapter):
    def __init__(self):
        self.context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        super().__init__()

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        host, pool = super().build_connection_pool_key_attributes(request, verify, cert)
        if verify is True:
            pool["ssl_context"] = self.context
        return host, pool


class Session(requests.Session):
    """HTTPS verifie avec les autorites du systeme, sans modification globale."""

    def __init__(self):
        super().__init__()
        self.mount("https://", SystemTrustAdapter())

    def request(self, *args, **kwargs):
        try:
            return super().request(*args, **kwargs)
        except requests.exceptions.SSLError as exc:
            raise requests.exceptions.SSLError(
                "Connexion HTTPS non verifiee. Verifiez les certificats de votre systeme "
                "ou indiquez un fichier PEM approuve via REQUESTS_CA_BUNDLE. "
                "Ne desactivez pas la verification des certificats."
            ) from exc
