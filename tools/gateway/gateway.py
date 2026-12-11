"""Read-only plant data gateway: OPC UA or Modbus TCP reads -> local queue -> platform ingestion API.

    python tools/gateway/gateway.py --config gateway.json [--once] [--state DIR]

The gateway only reads. It contains no call that writes to a PLC, DCS or OPC UA server, and the
configuration has no field for one. Every reading is stored in a local SQLite queue before it is
sent, so a network or platform outage loses nothing; a batch is retried with the same
idempotency key, which the platform uses to avoid duplicates. The token is read from its own
private file and never logged. status.json in the state directory shows what the gateway did.
"""
import argparse
import hashlib
import json
import math
import os
import sqlite3
import struct
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

MAX_RECORDS, MAX_BYTES = 1000, 200_000
RETRY_MAX_SECONDS = 60.   # longest wait between send attempts while the platform is unreachable
REGISTERS = {'int16': 1, 'uint16': 1, 'int32': 2, 'uint32': 2, 'float32': 2, 'float32_swapped': 2}
FORMATS = {'int16': '>h', 'uint16': '>H', 'int32': '>i', 'uint32': '>I', 'float32': '>f', 'float32_swapped': '>f'}


def decode(registers, data_type):
    """Big-endian registers to a number; float32_swapped has the low word first."""
    words = list(registers[:REGISTERS[data_type]])
    if data_type == 'float32_swapped':
        words.reverse()
    return struct.unpack(FORMATS[data_type], b''.join(struct.pack('>H', word & 0xFFFF) for word in words))[0]


def record(tag, value, quality, observed_at):
    """Platform record; a missing or non-finite value is always sent as quality 'missing'."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        value, quality = None, 'missing'
    else:
        value = value * tag.get('scale', 1.) + tag.get('offset', 0.)
    stamp = observed_at if observed_at.tzinfo else observed_at.replace(tzinfo=timezone.utc)
    return {'point_key': tag['point_key'], 'value': value, 'quality': quality,
            'observed_at': stamp.astimezone(timezone.utc).isoformat(timespec='microseconds')}


class ModbusReader:
    def __init__(self, settings, tags):
        from pymodbus.client import ModbusTcpClient
        self.tags, self.unit = tags, int(settings.get('unit_id', 1))
        self.client = ModbusTcpClient(settings['host'], port=int(settings.get('port', 502)), timeout=3)

    def read(self, now=None):
        now, out = now or datetime.now(timezone.utc), []
        if not self.client.connected:
            self.client.connect()
        for tag in self.tags:
            table, address = tag['address'].split(':')
            reader = self.client.read_holding_registers if table == 'hr' else self.client.read_input_registers
            try:
                reply = reader(int(address), count=REGISTERS[tag['data_type']], slave=self.unit)
                value = None if reply.isError() else decode(reply.registers, tag['data_type'])
            except Exception:
                value = None
            out.append(record(tag, value, 'good', now))
        return out

    def close(self):
        self.client.close()


SECURITY_POLICIES = ('Basic256Sha256', 'Aes128_Sha256_RsaOaep', 'Aes256_Sha256_RsaPss')
SECURITY_MODES = ('Sign', 'SignAndEncrypt')


class OpcUaReader:
    """Read-only OPC UA client. Optional 'security' (policy, mode, certificate, private_key, server_certificate,
    application_uri) and 'username' with the password taken from the environment variable named in
    'password_env' (default GATEWAY_OPCUA_PASSWORD); passwords are never stored in the configuration."""

    def __init__(self, settings, tags):
        from asyncua.sync import Client
        self.settings, self.tags, self.client = settings, tags, Client(settings['endpoint'], timeout=4)
        security = settings.get('security')
        if security:
            self.client.application_uri = security.get('application_uri', 'urn:boiler-gateway')
            parts = [security['policy'], security['mode'], security['certificate'], security['private_key']]
            if security.get('server_certificate'):
                parts.append(security['server_certificate'])
            self.client.set_security_string(','.join(parts))
        if settings.get('username'):
            password = os.environ.get(settings.get('password_env') or 'GATEWAY_OPCUA_PASSWORD')
            if not password:
                raise RuntimeError('opcua_password_not_in_environment')
            self.client.set_user(settings['username'])
            self.client.set_password(password)
        self.client.connect()
        self.nodes = [self.client.get_node(tag['address']) for tag in tags]

    def read(self, now=None):
        # One read cycle shares one timestamp by default, so the platform can align points;
        # 'timestamps': 'source' keeps each value's OPC UA source timestamp instead.
        now, out = now or datetime.now(timezone.utc), []
        for tag, node in zip(self.tags, self.nodes):
            try:
                data = node.read_data_value()
                status = data.StatusCode
                quality = 'good' if status.is_good() else 'uncertain' if status.is_uncertain() else 'bad'
                stamp = (data.SourceTimestamp or data.ServerTimestamp or now) if self.settings.get('timestamps') == 'source' else now
                out.append(record(tag, data.Value.Value if data.Value is not None else None, quality, stamp))
            except Exception:
                out.append(record(tag, None, 'missing', now))
        return out

    def close(self):
        self.client.disconnect()


class Queue:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS pending (id INTEGER PRIMARY KEY, record TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS rejected (id INTEGER PRIMARY KEY, record TEXT NOT NULL, error TEXT NOT NULL)')
        self.db.commit()

    def put(self, records):
        self.db.executemany('INSERT INTO pending (record) VALUES (?)', [(json.dumps(r, separators=(',', ':')),) for r in records])
        self.db.commit()

    def take(self):
        rows, size = [], 0
        for row_id, text in self.db.execute('SELECT id, record FROM pending ORDER BY id LIMIT ?', (MAX_RECORDS,)):
            if rows and size + len(text) > MAX_BYTES:
                break
            rows.append((row_id, json.loads(text)))
            size += len(text) + 1
        return rows

    def done(self, ids):
        self.db.executemany('DELETE FROM pending WHERE id = ?', [(i,) for i in ids])
        self.db.commit()

    def reject(self, rows, error):
        self.db.executemany('INSERT INTO rejected (record, error) VALUES (?, ?)', [(json.dumps(r), error) for _, r in rows])
        self.done([i for i, _ in rows])

    def count(self, table='pending'):
        return self.db.execute('SELECT COUNT(*) FROM ' + ('rejected' if table == 'rejected' else 'pending')).fetchone()[0]


class Sender:
    def __init__(self, url, source_key, token):
        self.endpoint, self.token = url.rstrip('/') + '/api/industrial/ingest/' + source_key + '/', token

    def send(self, records):
        """('sent' | 'retry' | 'rejected', detail, clock skew in seconds or None)."""
        body = json.dumps({'records': records}, separators=(',', ':')).encode()
        request = urllib.request.Request(self.endpoint, data=body, method='POST', headers={
            'Content-Type': 'application/json', 'Authorization': 'Bearer ' + self.token,
            'Idempotency-Key': 'gw-' + hashlib.sha256(body).hexdigest()[:48]})
        try:
            with urllib.request.urlopen(request, timeout=15) as reply:
                return 'sent', json.loads(reply.read()), _skew(reply.headers.get('Date'))
        except urllib.error.HTTPError as error:
            detail = error.read()[:300].decode('utf-8', 'replace')
            # Credentials, a paused source, overload and server faults are retried; data the platform
            # refuses (invalid record, conflicting reading) is set aside so it cannot block the queue.
            paused = error.code == 409 and 'source_not_live' in detail
            retry = error.code in (401, 403, 429) or error.code >= 500 or paused
            return ('retry' if retry else 'rejected'), detail, _skew(error.headers.get('Date'))
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            return 'retry', type(error).__name__, None


def _skew(header):
    try:
        return (datetime.now(timezone.utc) - parsedate_to_datetime(header)).total_seconds() if header else None
    except (TypeError, ValueError):
        return None


def load(path):
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    if config.get('schema') != 'boiler-gateway-v1' or not config.get('tags'):
        raise SystemExit('Unsupported gateway configuration')
    if any(key in json.dumps(config).lower() for key in ('"write"', 'write_register', 'write_value')):
        raise SystemExit('Write settings are not supported; the gateway is read-only')
    opcua = config.get('opcua') or {}
    if 'password' in opcua or 'password' in (opcua.get('security') or {}):
        raise SystemExit('Put the OPC UA password in an environment variable (password_env), not in the configuration')
    security = opcua.get('security')
    if security:
        if security.get('policy') not in SECURITY_POLICIES or security.get('mode') not in SECURITY_MODES:
            raise SystemExit('Unsupported OPC UA security policy or mode')
        for key in ('certificate', 'private_key') + (('server_certificate',) if security.get('server_certificate') else ()):
            if not Path(str(security.get(key))).is_file():
                raise SystemExit('OPC UA security file not found: ' + key)
    return config


def readers(config):
    groups = {}
    for tag in config['tags']:
        groups.setdefault(tag['protocol'], []).append(tag)
    made = []
    if groups.get('opcua'):
        made.append(OpcUaReader(config['opcua'], groups['opcua']))
    if groups.get('modbus'):
        made.append(ModbusReader(config['modbus'], groups['modbus']))
    return made


def flush(queue, sender, status):
    while True:
        rows = queue.take()
        if not rows:
            return True
        outcome, detail, skew = sender.send([r for _, r in rows])
        if skew is not None:
            status['clock_skew_seconds'] = round(skew, 3)
        if outcome == 'sent':
            queue.done([i for i, _ in rows])
            status['sent'] += len(rows)
            status['last_sent_at'] = datetime.now(timezone.utc).isoformat()
        elif outcome == 'rejected':
            queue.reject(rows, str(detail))
            status['rejected'] += len(rows)
            status['last_error'] = 'rejected_by_platform'
        else:
            status['last_error'] = 'platform_unreachable_or_busy'
            return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--config', required=True)
    parser.add_argument('--state', default=None, help='Directory for queue.sqlite3 and status.json')
    parser.add_argument('--once', action='store_true', help='Read once, send what is queued, then exit')
    parser.add_argument('--cycles', type=int, default=0, help='Stop after this many read cycles (tests); 0 runs until stopped')
    args = parser.parse_args(argv)
    config = load(args.config)
    state = Path(args.state or Path(args.config).with_suffix('.state'))
    state.mkdir(parents=True, exist_ok=True)
    token = Path(config['token_file']).read_text(encoding='utf-8').strip()
    queue, sender = Queue(state / 'queue.sqlite3'), Sender(config['platform_url'], config['source_key'], token)
    status = {'source_key': config['source_key'], 'tags': len(config['tags']), 'reads': 0, 'sent': 0, 'rejected': 0,
              'queued': queue.count(), 'last_error': None, 'clock_skew_seconds': None, 'started_at': datetime.now(timezone.utc).isoformat()}
    # Reading never slows down: when the platform is unreachable only the send attempts back off
    # (doubling up to RETRY_MAX_SECONDS) while every cycle keeps being read into the local queue.
    # Before 2026-11-08 the whole loop slept poll x backoff, so an outage cost readings at the source.
    active, backoff, next_send, cycles = [], 1., 0., 0
    try:
        while True:
            started = time.monotonic()
            try:
                active = active or readers(config)
                cycle = datetime.now(timezone.utc)   # every protocol in one cycle shares this timestamp
                for reader in active:
                    queue.put(reader.read(cycle))
                status['reads'] += 1
            except Exception as error:
                status['last_error'] = 'device_read_failed:' + type(error).__name__
                for reader in active:
                    try:
                        reader.close()
                    except Exception:
                        pass
                active = []
            poll = float(config['poll_seconds'])
            delivered = None
            if args.once or time.monotonic() >= next_send:
                delivered = flush(queue, sender, status)
                backoff = 1. if delivered else min(backoff * 2, RETRY_MAX_SECONDS / poll if poll > 0 else 1.)
                next_send = 0. if delivered else time.monotonic() + poll * backoff
            status.update(queued=queue.count(), rejected_total=queue.count('rejected'), updated_at=datetime.now(timezone.utc).isoformat(),
                          next_send_in_s=round(max(0., next_send - time.monotonic()), 1))
            (state / 'status.json').write_text(json.dumps(status, indent=1), encoding='utf-8')
            if args.once:
                return 0 if delivered else 2
            cycles += 1
            if args.cycles and cycles >= args.cycles:
                return 0
            time.sleep(max(.1, poll - (time.monotonic() - started)))
    finally:
        for reader in active:
            try:
                reader.close()
            except Exception:
                pass


if __name__ == '__main__':
    raise SystemExit(main())
