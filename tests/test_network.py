import ssl
import unittest
from unittest.mock import patch

import requests

from panopy.network import Session, SystemTrustAdapter


class NetworkTests(unittest.TestCase):
    def test_adapter_uses_system_trust_but_respects_explicit_ca_bundle(self):
        adapter = SystemTrustAdapter()
        request = requests.Request("GET", "https://example.com").prepare()
        _, pool = adapter.build_connection_pool_key_attributes(request, True)
        self.assertIs(pool["ssl_context"], adapter.context)
        self.assertEqual(adapter.context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(adapter.context.check_hostname)
        _, custom = adapter.build_connection_pool_key_attributes(request, "approved.pem")
        self.assertEqual(custom["ca_certs"], "approved.pem")
        self.assertNotIn("ssl_context", custom)

    def test_certificate_failure_is_actionable_and_not_suppressed(self):
        with Session() as session, patch.object(requests.Session, "request",
                                              side_effect=requests.exceptions.SSLError("invalid")):
            with self.assertRaisesRegex(requests.exceptions.SSLError, "REQUESTS_CA_BUNDLE") as error:
                session.get("https://example.com")
            self.assertIsInstance(error.exception.__cause__, requests.exceptions.SSLError)
