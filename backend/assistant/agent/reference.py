"""Killable deterministic local reference calculation; no database or provider access."""
import json
import sys
from api import engine

if __name__=='__main__':
    demand=float(sys.argv[1])
    if not 1<=demand<=110:raise ValueError('invalid demand')
    result=engine.optimize(demand)
    print(json.dumps({'nature':'simulated','demand':demand,'demand_unit':'t/h','saved':False,'applied_to_equipment':False,
                      'candidate_count':len(result['pareto']),
                      'selected':{k:result['selected'][k] for k in ('steam','fuel','unmet','efficiency')},
                      'steam_unit':'t/h','fuel_unit':'kg/h'},allow_nan=False))
