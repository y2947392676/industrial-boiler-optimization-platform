"""Simulated boiler signals over OPC UA and Modbus TCP, for testing the gateway without a plant.

    python tools/gateway/simulator.py --opcua-port 48400 --modbus-port 50200 --seconds 300

All values are synthetic random walks around a nominal operating point; they are not plant data.
OPC UA nodes are ns=2;s=Boiler1.<Name>. Modbus holding registers start at 0, two registers per
value, float32 big-endian, in the order of SIGNALS.
"""
import argparse
import random
import struct
import threading
import time

SIGNALS = [('SteamFlow', 50.0, .3), ('SteamPressure', 9.5, .02), ('SteamTemperature', 430.0, .4), ('FeedwaterFlow', 51.5, .3),
           ('FeedwaterTemperature', 140.0, .2), ('OxygenLeft', 3.2, .05), ('OxygenRight', 3.3, .05), ('FlueGasTemperature', 165.0, .3),
           ('AirTemperature', 25.0, .05)]


def float_registers(value):
    high, low = struct.unpack('>HH', struct.pack('>f', value))
    return [high, low]


class _PasswordUsers:
    """Test-only user check for the simulated OPC UA server."""
    def __init__(self, users):
        self.users = dict(users)

    def get_user(self, iserver, username=None, password=None, certificate=None):
        from asyncua.server.user_managers import User, UserRole
        return User(role=UserRole.User) if username in self.users and self.users[username] == password else None


def make_test_certificate(folder, name, uri, server=False):
    """Self-signed OPC UA application certificate for tests: returns (private key .pem, certificate .der)."""
    from pathlib import Path
    from asyncua.crypto import cert_gen
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.x509.oid import ExtendedKeyUsageOID
    folder = Path(folder)
    key = cert_gen.generate_private_key()
    usage = ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH
    cert = cert_gen.generate_self_signed_app_certificate(key, name, {}, [x509.UniformResourceIdentifier(uri), x509.DNSName('localhost')], [usage])
    key_path, cert_path = folder / (name + '-key.pem'), folder / (name + '-cert.der')
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.DER))
    return key_path, cert_path


class Simulator:
    def __init__(self, opcua_port=None, modbus_port=None, seed=7, security=None):
        # security (tests only): {'certificate': der path, 'private_key': pem path, 'users': {name: password}}
        # -> the OPC UA endpoint offers Basic256Sha256 SignAndEncrypt with user-name login only.
        self.security = security
        self.random, self.values = random.Random(seed), {name: nominal for name, nominal, _ in SIGNALS}
        self.opcua_port, self.modbus_port, self.server, self.variables, self.context = opcua_port, modbus_port, None, {}, None
        self.frozen = set()

    def start(self):
        if self.opcua_port:
            from asyncua.sync import Server
            self.server = Server()
            self.server.set_endpoint('opc.tcp://127.0.0.1:%d/boiler/' % self.opcua_port)
            if self.security:
                from asyncua import ua
                self.server.load_certificate(str(self.security['certificate']))
                self.server.load_private_key(str(self.security['private_key']))
                self.server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
                self.server.set_identity_tokens([ua.UserNameIdentityToken])
                self.server.aio_obj.iserver.user_manager = _PasswordUsers(self.security['users'])
            namespace = self.server.register_namespace('urn:boiler-simulator')
            boiler = self.server.nodes.objects.add_object(namespace, 'Boiler1')
            for name, nominal, _ in SIGNALS:
                self.variables[name] = boiler.add_variable('ns=%d;s=Boiler1.%s' % (namespace, name), name, float(nominal))
            self.server.start()
        if self.modbus_port:
            from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext, ModbusSlaveContext
            from pymodbus.server import StartTcpServer
            block = ModbusSequentialDataBlock(0, [0] * (2 * len(SIGNALS) + 10))
            self.context = ModbusServerContext(slaves=ModbusSlaveContext(hr=block), single=True)
            threading.Thread(target=StartTcpServer, kwargs={'context': self.context, 'address': ('127.0.0.1', self.modbus_port)},
                             daemon=True).start()
        self.publish()

    def step(self):
        for name, nominal, sigma in SIGNALS:
            if name not in self.frozen:
                value = self.values[name] + self.random.gauss(0, sigma) - .02 * (self.values[name] - nominal)
                self.values[name] = value
        self.publish()

    def publish(self):
        for index, (name, _, _) in enumerate(SIGNALS):
            if name in self.variables:
                self.variables[name].write_value(float(self.values[name]))
            if self.context is not None:
                self.context[0].setValues(3, 2 * index, float_registers(self.values[name]))

    def stop(self):
        if self.server is not None:
            self.server.stop()
        if self.context is not None:
            from pymodbus.server import ServerStop
            ServerStop()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--opcua-port', type=int)
    parser.add_argument('--modbus-port', type=int)
    parser.add_argument('--seconds', type=float, default=300)
    parser.add_argument('--interval', type=float, default=1)
    args = parser.parse_args()
    simulator = Simulator(args.opcua_port, args.modbus_port)
    simulator.start()
    end = time.monotonic() + args.seconds
    try:
        while time.monotonic() < end:
            time.sleep(args.interval)
            simulator.step()
    finally:
        simulator.stop()
