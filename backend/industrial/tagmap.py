"""Tag-mapping sheet for connecting a plant: one CSV row per measured point.

The same sheet produces the platform configuration (source, assets, points, roles, 3-D part
binding, review limits) and the read-only gateway configuration (protocol addresses). Rows are
validated together and every problem is reported with its row number; nothing is written on
a dry run. The sheet never contains credentials.
"""
import csv
import hashlib
import io
import math
import re

KEY = re.compile(r'^[a-z0-9][a-z0-9_-]{0,79}$')
COLUMNS = ('asset_key', 'asset_name', 'asset_kind', 'point_key', 'point_name', 'unit', 'role', 'plant_part',
           'protocol', 'address', 'data_type', 'scale', 'offset', 'low_limit', 'high_limit', 'description')
REQUIRED = ('asset_key', 'asset_name', 'point_key', 'point_name', 'protocol')
ROLES = {'o2', 'air_flow', 'steam_flow', 'spray_flow', 'spray_valve', 'feedwater_flow', 'feedwater_temperature', 'feedwater_pressure',
         'steam_pressure', 'steam_temperature', 'drum_pressure', 'drum_level', 'firing_rate', 'fuel_flow', 'supply_temperature',
         'return_temperature', 'flue_gas_temperature', 'air_temperature', 'co', 'nox'}
PARTS = {'UpperDrum', 'LowerDrum', 'SteamOutlet', 'SafetyValves', 'Burner', 'FuelInlet', 'FeedwaterInlet', 'FlueOutlet',
         'ConvectionBank', 'WaterWallsLeft', 'WaterWallsRight', 'Refractory', 'Blowdown', 'Instruments', 'Economizer',
         'ForcedFan', 'InducedFan'}
PROTOCOLS = ('opcua', 'modbus', 'manual')
MODBUS_TYPES = ('int16', 'uint16', 'int32', 'uint32', 'float32', 'float32_swapped')
MODBUS_ADDRESS = re.compile(r'^(hr|ir):(\d{1,5})$')


def _number(text, default=None):
    if text in (None, ''):
        return default
    value = float(text)
    if not math.isfinite(value):
        raise ValueError
    return value


def parse(text):
    """Rows, errors and warnings from CSV text (UTF-8, header row with the COLUMNS names)."""
    reader = csv.DictReader(io.StringIO(text.lstrip('﻿')))
    header = [name.strip() for name in (reader.fieldnames or [])]
    errors, warnings, rows = [], [], []
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        return [], ['header: missing columns ' + ', '.join(missing)], []
    seen, assets = set(), {}
    for number, raw in enumerate(reader, start=2):
        row = {name: (raw.get(name) or '').strip() for name in COLUMNS}
        problems = ['%s is required' % name for name in REQUIRED if not row[name]]
        for name in ('asset_key', 'point_key'):
            if row[name] and not KEY.fullmatch(row[name]):
                problems.append(name + ' must be lower-case letters, digits, - or _')
        if row['point_key'] in seen:
            problems.append('duplicate point_key')
        seen.add(row['point_key'])
        previous = assets.setdefault(row['asset_key'], (row['asset_name'], row['asset_kind']))
        if previous != (row['asset_name'], row['asset_kind']):
            problems.append('asset_name/asset_kind differ from an earlier row of the same asset')
        if row['role'] and row['role'] not in ROLES:
            problems.append('unknown role ' + row['role'])
        if row['plant_part'] and row['plant_part'] not in PARTS:
            problems.append('unknown plant_part ' + row['plant_part'])
        if row['protocol'] not in PROTOCOLS:
            problems.append('protocol must be opcua, modbus or manual')
        elif row['protocol'] == 'opcua' and not re.match(r'^(ns=\d+;)?[isgb]=.+$', row['address']):
            problems.append('opcua address must be a NodeId such as ns=2;s=Boiler1.SteamFlow')
        elif row['protocol'] == 'modbus':
            if not MODBUS_ADDRESS.fullmatch(row['address']):
                problems.append('modbus address must look like hr:100 or ir:100 (zero-based register)')
            if row['data_type'] not in MODBUS_TYPES:
                problems.append('modbus data_type must be one of ' + ', '.join(MODBUS_TYPES))
        try:
            scale, offset = _number(row['scale'], 1.), _number(row['offset'], 0.)
            low, high = _number(row['low_limit']), _number(row['high_limit'])
            if scale == 0:
                problems.append('scale must not be zero')
            if low is not None and high is not None and not low < high:
                problems.append('low_limit must be below high_limit')
        except ValueError:
            problems.append('scale, offset and limits must be finite numbers')
            scale = offset = low = high = None
        if not row['unit']:
            warnings.append('row %d: unit is empty; it will be stored as unknown' % number)
        if not row['role']:
            warnings.append('row %d: no role; efficiency indicators will not use this point' % number)
        if low is None and high is None and row['protocol'] != 'manual':
            warnings.append('row %d: no review limits; only missing, stale and calibrated pattern checks apply' % number)
        if problems:
            errors += ['row %d (%s): %s' % (number, row['point_key'] or '?', problem) for problem in problems]
            continue
        rows.append({**row, 'unit': row['unit'] or 'unknown', 'scale': scale, 'offset': offset, 'low_limit': low, 'high_limit': high})
    if not rows and not errors:
        errors.append('the sheet has no point rows')
    return rows, errors, warnings


def platform_manifest(rows, *, source_key, source_name, sampling_seconds, sheet_sha256, fuel=None, pressure_basis=None):
    assets = {}
    for row in rows:
        assets.setdefault(row['asset_key'], {'key': row['asset_key'], 'name': row['asset_name'], 'kind': row['asset_kind']})
    metadata = {'sampling_interval_s': sampling_seconds, 'tag_mapping_sha256': sheet_sha256,
                'point_roles': {row['point_key']: row['role'] for row in rows if row['role']},
                'plant_binding': {row['point_key']: row['plant_part'] for row in rows if row['plant_part']},
                'time_semantics': 'gateway_utc', 'target_factory': True}
    if fuel:
        metadata['fuel'] = fuel
    if pressure_basis:
        metadata['pressure_basis'] = pressure_basis
    return {'source': {'key': source_key, 'name': source_name, 'nature': 'live', 'metadata': metadata,
                       'description': 'Configured from a tag-mapping sheet; readings arrive through the read-only gateway.'},
            'assets': list(assets.values()),
            'points': [{'key': row['point_key'], 'asset_key': row['asset_key'], 'name': row['point_name'], 'unit': row['unit'],
                        'description': row['description']} for row in rows]}


def opcua_access(username=None, password_env=None, policy=None, mode=None, certificate=None, private_key=None, server_certificate=None):
    """Optional OPC UA login and security block for the gateway (2026-11-08); the password itself is never stored."""
    access = {}
    if username:
        access.update(username=username, password_env=password_env or 'GATEWAY_OPCUA_PASSWORD')
    if policy or mode or certificate or private_key:
        if not (policy and mode and certificate and private_key):
            raise ValueError('OPC UA security needs policy, mode, certificate and private key together')
        access['security'] = {'policy': policy, 'mode': mode, 'certificate': certificate, 'private_key': private_key,
                              'application_uri': 'urn:boiler-gateway', **({'server_certificate': server_certificate} if server_certificate else {})}
    return access


def gateway_config(rows, *, source_key, platform_url, token_file, sampling_seconds, opcua_endpoint=None, modbus=None, opcua_access_settings=None):
    tags = [{'point_key': row['point_key'], 'protocol': row['protocol'], 'address': row['address'],
             'data_type': row['data_type'] or None, 'scale': row['scale'], 'offset': row['offset']}
            for row in rows if row['protocol'] != 'manual']
    config = {'schema': 'boiler-gateway-v1', 'source_key': source_key, 'platform_url': platform_url.rstrip('/'),
              'token_file': token_file, 'poll_seconds': sampling_seconds, 'tags': tags}
    if any(tag['protocol'] == 'opcua' for tag in tags):
        config['opcua'] = {'endpoint': opcua_endpoint or 'opc.tcp://127.0.0.1:4840', **(opcua_access_settings or {})}
    if any(tag['protocol'] == 'modbus' for tag in tags):
        config['modbus'] = modbus or {'host': '127.0.0.1', 'port': 502, 'unit_id': 1}
    return config


def sheet_sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()
