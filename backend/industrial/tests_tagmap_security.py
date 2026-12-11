"""Gateway configuration with OPC UA login and security from the tag-mapping import (2026-11-08)."""
from django.test import SimpleTestCase

from . import tagmap

ROWS = [{'point_key': 'p', 'protocol': 'opcua', 'address': 'ns=2;s=Boiler1.SteamPressure', 'data_type': '', 'scale': 1.0, 'offset': 0.0}]


class GatewaySecurityConfigTests(SimpleTestCase):
    def build(self, access):
        return tagmap.gateway_config(ROWS, source_key='s', platform_url='http://127.0.0.1:8000/', token_file='t.txt',
                                     sampling_seconds=5, opcua_endpoint='opc.tcp://plc:4840/', opcua_access_settings=access)

    def test_anonymous_by_default(self):
        self.assertEqual(self.build(tagmap.opcua_access())['opcua'], {'endpoint': 'opc.tcp://plc:4840/'})

    def test_username_and_security_without_storing_a_password(self):
        access = tagmap.opcua_access('gateway_ro', None, 'Basic256Sha256', 'SignAndEncrypt', 'gw.der', 'gw.pem', 'srv.der')
        opcua = self.build(access)['opcua']
        self.assertEqual(opcua['username'], 'gateway_ro')
        self.assertEqual(opcua['password_env'], 'GATEWAY_OPCUA_PASSWORD')
        self.assertEqual(opcua['security']['server_certificate'], 'srv.der')
        self.assertNotIn('password', opcua)
        self.assertNotIn('password', opcua['security'])

    def test_partial_security_is_refused(self):
        with self.assertRaises(ValueError):
            tagmap.opcua_access(policy='Basic256Sha256', mode='Sign')
