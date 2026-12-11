"""Best-effort atomic status snapshots, including Windows sharing conflicts."""
import json
import logging
import os
from pathlib import Path
import time
import uuid

LOG = logging.getLogger('operations.state_file')


def write_json_atomic(path, value, retries=5, delay=0.05):
    """Return success; exhausted filesystem errors must not kill a service.

    `retries` counts attempts after the initial write. A failed status write
    preserves the previous snapshot, so readers still enforce their age limit.
    Log metadata only, never the submitted state or exception message.
    """
    destination = Path(path)
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    temporary = destination.with_name(destination.name + '.' + uuid.uuid4().hex + '.partial')
    try:
        for attempt in range(retries + 1):
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(encoded, encoding='utf-8')
                os.replace(temporary, destination)
                return True
            except OSError as error:
                if attempt == retries:
                    LOG.warning('state_file_write_failed', extra={
                        'failure_type': type(error).__name__, 'attempts': attempt + 1})
                    return False
                time.sleep(delay)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError as error:
            LOG.warning('state_file_cleanup_failed', extra={'failure_type': type(error).__name__})
