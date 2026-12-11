"""Full regression suite on an attested disposable MySQL instance only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from isolated_mysql import temporary_mysql, ROOT

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
with temporary_mysql(out) as instance:
    with (out/'tests.log').open('wb') as log:
        result=subprocess.run([sys.executable,'-X','utf8','backend/manage.py','test','api','jobs','operations','reviews',
            'industrial','alerts','forecasting','replay','assistant','optimization','-v','1'],cwd=ROOT,env=instance['environment'],stdout=log,stderr=log,timeout=300)
    proof={'status':'passed' if result.returncode==0 else 'failed','exit_code':result.returncode,'scope':'attested temporary instance only'}
    (out/'result.json').write_text(json.dumps(proof,indent=2),encoding='utf-8')
print(json.dumps(proof),flush=True)
sys.exit(result.returncode)
