"""Gateway tests: decoding, records, queue, sending outcomes and real reads from the simulator.

    python -m unittest discover -s tools/gateway -p "test_*.py"
"""
import json
import os
import math
import socket
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import gateway
from simulator import Simulator, float_registers


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class Platform(BaseHTTPRequestHandler):
    """Stub ingestion endpoint; answers with the status queued in the class attribute."""
    answers, seen = [], []

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        Platform.seen.append((self.headers['Idempotency-Key'], json.loads(body)))
        status, payload = Platform.answers.pop(0)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def log_message(self, *args):
        pass


class UnitTests(unittest.TestCase):
    def test_register_decoding(self):
        self.assertAlmostEqual(gateway.decode(float_registers(9.5), 'float32'), 9.5, places=6)
        self.assertAlmostEqual(gateway.decode(list(reversed(float_registers(-3.25))), 'float32_swapped'), -3.25, places=6)
        self.assertEqual(gateway.decode([0xFFFE], 'int16'), -2)
        self.assertEqual(gateway.decode([0x0001, 0x0000], 'uint32'), 65536)

    def test_records_scale_values_and_mark_bad_numbers_missing(self):
        tag = {'point_key': 'p', 'scale': 2., 'offset': 1.}
        naive = datetime(2026, 11, 1, 1, 2, 3)
        self.assertEqual(gateway.record(tag, 3.0, 'good', naive), {'point_key': 'p', 'value': 7.0, 'quality': 'good',
                                                                    'observed_at': '2026-11-01T01:02:03.000000+00:00'})
        self.assertEqual(gateway.record(tag, math.nan, 'good', naive)['quality'], 'missing')
        self.assertIsNone(gateway.record(tag, True, 'good', naive)['value'])

    def test_queue_limits_batches_and_keeps_rejected_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            queue = gateway.Queue(Path(folder) / 'q.sqlite3')
            try:
                queue.put([{'point_key': 'p', 'value': i, 'quality': 'good', 'observed_at': 'x' * 300} for i in range(1500)])
                batch = queue.take()
                self.assertLessEqual(len(batch), gateway.MAX_RECORDS)
                # The request body uses compact JSON, as the queue does when it counts bytes.
                self.assertLessEqual(sum(len(json.dumps(r, separators=(',', ':'))) + 1 for _, r in batch), gateway.MAX_BYTES)
                queue.reject(batch[:2], 'invalid')
                self.assertEqual((queue.count(), queue.count('rejected')), (1498, 2))
            finally:
                queue.db.close()

    def test_configuration_with_write_settings_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'c.json'
            path.write_text(json.dumps({'schema': 'boiler-gateway-v1', 'tags': [{'point_key': 'p', 'write': True}]}), encoding='utf-8')
            with self.assertRaises(SystemExit):
                gateway.load(path)

    def test_sender_outcomes_and_stable_idempotency_key(self):
        port = free_port()
        server = HTTPServer(('127.0.0.1', port), Platform)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            sender = gateway.Sender('http://127.0.0.1:%d' % port, 'src', 't' * 40)
            records = [{'point_key': 'p', 'value': 1.0, 'quality': 'good', 'observed_at': '2026-11-01T00:00:00+00:00'}]
            Platform.answers[:] = [(201, {'rows_created': 1}), (200, {'replayed': True}), (400, {'error': 'unknown_point'}),
                                   (409, {'error': 'source_not_live'}), (409, {'error': 'existing_observation_conflict'}), (503, {})]
            outcomes = [sender.send(records)[0] for _ in range(6)]
            self.assertEqual(outcomes, ['sent', 'sent', 'rejected', 'retry', 'rejected', 'retry'])
            self.assertEqual(len({key for key, _ in Platform.seen[-6:]}), 1)
            self.assertEqual(gateway.Sender('http://127.0.0.1:9', 'src', 't' * 40).send(records)[0], 'retry')
        finally:
            server.shutdown()


class SimulatorReadTests(unittest.TestCase):
    def test_both_protocols_read_the_simulated_values_with_one_cycle_time(self):
        opcua_port, modbus_port = free_port(), free_port()
        simulator = Simulator(opcua_port, modbus_port)
        simulator.start()
        time.sleep(1.5)
        try:
            simulator.step()
            opcua = gateway.OpcUaReader({'endpoint': 'opc.tcp://127.0.0.1:%d/boiler/' % opcua_port},
                                        [{'point_key': 'o2', 'protocol': 'opcua', 'address': 'ns=2;s=Boiler1.OxygenLeft'},
                                         {'point_key': 'nope', 'protocol': 'opcua', 'address': 'ns=2;s=Boiler1.Missing'}])
            modbus = gateway.ModbusReader({'host': '127.0.0.1', 'port': modbus_port, 'unit_id': 1},
                                          [{'point_key': 'p', 'protocol': 'modbus', 'address': 'hr:2', 'data_type': 'float32'}])
            cycle = datetime.now(timezone.utc)
            rows = opcua.read(cycle) + modbus.read(cycle)
            opcua.close()
            modbus.close()
        finally:
            simulator.stop()
        self.assertAlmostEqual(rows[0]['value'], simulator.values['OxygenLeft'], places=6)
        self.assertEqual(rows[1]['quality'], 'missing')
        self.assertAlmostEqual(rows[2]['value'], simulator.values['SteamPressure'], places=4)
        self.assertEqual(len({row['observed_at'] for row in rows}), 1)


class OutageTests(unittest.TestCase):
    """2026-11-08: while the platform is unreachable the gateway keeps reading every cycle; only sending backs off."""
    def test_reading_continues_during_outage_and_the_queue_drains_afterwards(self):
        modbus_port = free_port()
        simulator = Simulator(None, modbus_port)
        simulator.start()
        time.sleep(1.0)
        folder = Path(tempfile.mkdtemp())
        (folder / 'token.txt').write_text('t' * 40, encoding='utf-8')
        config = {'schema': 'boiler-gateway-v1', 'source_key': 'src', 'platform_url': 'http://127.0.0.1:9', 'poll_seconds': .2,
                  'token_file': str(folder / 'token.txt'), 'modbus': {'host': '127.0.0.1', 'port': modbus_port, 'unit_id': 1},
                  'tags': [{'point_key': 'p', 'protocol': 'modbus', 'address': 'hr:2', 'data_type': 'float32'}]}
        (folder / 'down.json').write_text(json.dumps(config), encoding='utf-8')
        try:
            began = time.monotonic()
            self.assertEqual(gateway.main(['--config', str(folder / 'down.json'), '--state', str(folder / 'state'), '--cycles', '8']), 0)
            elapsed = time.monotonic() - began
            status = json.loads((folder / 'state' / 'status.json').read_text(encoding='utf-8'))
            self.assertEqual(status['reads'], 8)
            self.assertEqual(status['queued'], 8)
            # Eight cycles at 0.2 s plus a few refused connection attempts (about a second each on Windows);
            # the old loop slept 0.4 + 0.8 + 1.6 + 3.2 + 6.4 + ... seconds between reads (over 25 s here).
            self.assertLess(elapsed, 15.0)
            port = free_port()
            server = HTTPServer(('127.0.0.1', port), Platform)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                Platform.answers[:] = [(201, {'rows_created': 9})]
                config['platform_url'] = 'http://127.0.0.1:%d' % port
                (folder / 'up.json').write_text(json.dumps(config), encoding='utf-8')
                self.assertEqual(gateway.main(['--config', str(folder / 'up.json'), '--state', str(folder / 'state'), '--once']), 0)
                status = json.loads((folder / 'state' / 'status.json').read_text(encoding='utf-8'))
                self.assertEqual(status['queued'], 0)
                self.assertEqual(len(Platform.seen[-1][1]['records']), 9)
            finally:
                server.shutdown()
        finally:
            simulator.stop()


if __name__ == '__main__':
    unittest.main()


class SecureOpcUaTests(unittest.TestCase):
    """2026-11-08: certificate + user-name login against a simulated server that offers no unencrypted endpoint."""
    def test_secure_login_reads_and_anonymous_or_inline_password_is_refused(self):
        from simulator import make_test_certificate
        folder = Path(tempfile.mkdtemp())
        server_key, server_cert = make_test_certificate(folder, 'server', 'urn:boiler-simulator', server=True)
        client_key, client_cert = make_test_certificate(folder, 'gateway', 'urn:boiler-gateway')
        port = free_port()
        simulator = Simulator(port, None, security={'certificate': server_cert, 'private_key': server_key, 'users': {'gateway': 'test-secret-1'}})
        simulator.start()
        time.sleep(1.5)
        tags = [{'point_key': 'p', 'protocol': 'opcua', 'address': 'ns=2;s=Boiler1.SteamPressure'}]
        endpoint = 'opc.tcp://127.0.0.1:%d/boiler/' % port
        secure = {'endpoint': endpoint, 'username': 'gateway', 'password_env': 'TEST_GATEWAY_OPCUA_PASSWORD',
                  'security': {'policy': 'Basic256Sha256', 'mode': 'SignAndEncrypt', 'certificate': str(client_cert), 'private_key': str(client_key)}}
        try:
            with self.assertRaises(Exception):
                gateway.OpcUaReader({'endpoint': endpoint}, tags)
            os.environ.pop('TEST_GATEWAY_OPCUA_PASSWORD', None)
            with self.assertRaises(RuntimeError):
                gateway.OpcUaReader(secure, tags)
            os.environ['TEST_GATEWAY_OPCUA_PASSWORD'] = 'test-secret-1'
            reader = gateway.OpcUaReader(secure, tags)
            rows = reader.read()
            reader.close()
            self.assertEqual(rows[0]['quality'], 'good')
            self.assertAlmostEqual(rows[0]['value'], simulator.values['SteamPressure'], places=4)
        finally:
            os.environ.pop('TEST_GATEWAY_OPCUA_PASSWORD', None)
            simulator.stop()
        config = {'schema': 'boiler-gateway-v1', 'tags': tags, 'opcua': {**secure, 'password': 'inline'}}
        (folder / 'inline.json').write_text(json.dumps(config), encoding='utf-8')
        with self.assertRaises(SystemExit):
            gateway.load(folder / 'inline.json')
        config['opcua'] = {**secure, 'security': {**secure['security'], 'policy': 'None'}}
        (folder / 'weak.json').write_text(json.dumps(config), encoding='utf-8')
        with self.assertRaises(SystemExit):
            gateway.load(folder / 'weak.json')
