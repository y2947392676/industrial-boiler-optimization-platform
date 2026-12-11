import hashlib
import json
import secrets
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from alerts.models import WarningRule
from industrial import tagmap
from industrial.configuration import configure_source
from industrial.models import DataSource
from industrial.service import IngestionError


class Command(BaseCommand):
    help = ('Validate a tag-mapping sheet (CSV) and, with --apply, configure the live source, its review rules and '
            'a read-only gateway configuration. Dry run by default; the ingestion token goes to a new private file only.')

    def add_arguments(self, parser):
        parser.add_argument('sheet')
        parser.add_argument('--source-key', required=True)
        parser.add_argument('--source-name', required=True)
        parser.add_argument('--sampling-seconds', type=float, default=5.)
        parser.add_argument('--fuel', choices=sorted(['natural_gas', 'light_oil', 'coal', 'other']))
        parser.add_argument('--pressure-basis', choices=['gauge', 'absolute'])
        parser.add_argument('--platform-url', default='http://127.0.0.1:8000')
        parser.add_argument('--opcua-endpoint')
        parser.add_argument('--opcua-username', help='Read-only OPC UA account; the password goes in an environment variable')
        parser.add_argument('--opcua-password-env', help='Environment variable holding the OPC UA password (default GATEWAY_OPCUA_PASSWORD)')
        parser.add_argument('--opcua-policy', choices=['Basic256Sha256', 'Aes128_Sha256_RsaOaep', 'Aes256_Sha256_RsaPss'])
        parser.add_argument('--opcua-mode', choices=['Sign', 'SignAndEncrypt'])
        parser.add_argument('--opcua-certificate', help='Gateway certificate (.der) for OPC UA security')
        parser.add_argument('--opcua-private-key', help='Gateway private key (.pem) for OPC UA security')
        parser.add_argument('--opcua-server-certificate', help='Server certificate (.der) to pin, optional')
        parser.add_argument('--modbus-host', default='127.0.0.1')
        parser.add_argument('--modbus-port', type=int, default=502)
        parser.add_argument('--modbus-unit', type=int, default=1)
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--token-output', help='New private file for the gateway token (required with --apply)')
        parser.add_argument('--gateway-config', help='Where to write the gateway configuration JSON (required with --apply)')

    def handle(self, *args, **options):
        text = Path(options['sheet']).read_text(encoding='utf-8-sig')
        rows, errors, warnings = tagmap.parse(text)
        if not 1 <= options['sampling_seconds'] <= 3600:
            errors.append('sampling-seconds must be between 1 and 3600')
        digest = tagmap.sheet_sha256(text)
        stale_after = max(60., 5 * options['sampling_seconds'])
        report = {'mode': 'apply' if options['apply'] else 'dry_run', 'sheet_sha256': digest, 'points': len(rows),
                  'assets': len({row['asset_key'] for row in rows}), 'errors': errors, 'warnings': warnings,
                  'rules': {'missing': len(rows), 'stale': len(rows), 'limits': sum((row['low_limit'] is not None) + (row['high_limit'] is not None) for row in rows)},
                  'stale_after_seconds': stale_after}
        if errors or not options['apply']:
            self.stdout.write(json.dumps(report, ensure_ascii=False, indent=1))
            if errors:
                raise CommandError('The sheet has %d problem(s); nothing was written.' % len(errors))
            return
        if not options['token_output'] or not options['gateway_config']:
            raise CommandError('--apply needs --token-output and --gateway-config')
        token_path, config_path = Path(options['token_output']).resolve(), Path(options['gateway_config']).resolve()
        if token_path.exists():
            raise CommandError('Token output already exists; choose a new private file.')
        manifest = tagmap.platform_manifest(rows, source_key=options['source_key'], source_name=options['source_name'],
                                            sampling_seconds=options['sampling_seconds'], sheet_sha256=digest,
                                            fuel=options['fuel'], pressure_basis=options['pressure_basis'])
        created = False
        try:
            with transaction.atomic():
                source, points = configure_source(manifest)
                source = DataSource.objects.select_for_update().get(pk=source.pk)
                if source.token_hash:
                    raise IngestionError('token_exists_use_configure_industrial_source_rotate')
                for row in rows:
                    point = points[row['point_key']]
                    wanted = [('missing', None, 1, 'Missing reading from the gateway.'),
                              ('stale', stale_after, 1, 'No new reading for longer than the configured timeout.')]
                    if row['high_limit'] is not None:
                        wanted.append(('above', row['high_limit'], 3, 'Review limit from the tag-mapping sheet.'))
                    if row['low_limit'] is not None:
                        wanted.append(('below', row['low_limit'], 3, 'Review limit from the tag-mapping sheet.'))
                    for kind, threshold, consecutive, description in wanted:
                        if WarningRule.objects.filter(point=point, kind=kind).exists():
                            continue
                        rule = WarningRule(name=point.name, point=point, kind=kind, threshold=threshold,
                                           min_consecutive=consecutive, description=description)
                        rule.full_clean()
                        rule.save()
                token = secrets.token_urlsafe(48)
                source.token_hash = hashlib.sha256(token.encode()).hexdigest()
                source.save(update_fields=['token_hash'])
                token_path.parent.mkdir(parents=True, exist_ok=True)
                with token_path.open('x', encoding='utf-8') as stream:
                    created = True
                    stream.write(token + '\n')
                config = tagmap.gateway_config(rows, source_key=source.key, platform_url=options['platform_url'],
                                               token_file=str(token_path), sampling_seconds=options['sampling_seconds'],
                                               opcua_endpoint=options['opcua_endpoint'],
                                               modbus={'host': options['modbus_host'], 'port': options['modbus_port'], 'unit_id': options['modbus_unit']},
                                               opcua_access_settings=tagmap.opcua_access(
                                                   options['opcua_username'], options['opcua_password_env'], options['opcua_policy'],
                                                   options['opcua_mode'], options['opcua_certificate'], options['opcua_private_key'],
                                                   options['opcua_server_certificate']))
                config_path.parent.mkdir(parents=True, exist_ok=True)
                config_path.write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding='utf-8')
        except (IngestionError, ValidationError, OSError, KeyError, TypeError, ValueError) as exc:
            if created:
                token_path.unlink(missing_ok=True)
            raise CommandError(str(exc)) from None
        report['gateway_config'] = str(config_path)
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=1))
