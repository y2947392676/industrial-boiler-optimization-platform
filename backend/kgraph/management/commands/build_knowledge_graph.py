"""Learn the knowledge graph from the public boiler record, test it on simulated faults and save it.

    python manage.py build_knowledge_graph            # writes data/processed/knowledge_graph.json
    python manage.py build_knowledge_graph --check    # build and print, do not write
"""
from django.core.management.base import BaseCommand

from kgraph import learn


class Command(BaseCommand):
    help = 'Learn the knowledge graph from data/processed/boiler_history.json and score it on simulated faults.'

    def add_arguments(self, parser):
        parser.add_argument('--check', action='store_true', help='build and report without writing the file')

    def handle(self, *args, **options):
        graph = learn.build()
        e = graph['evaluation']
        high = sum(1 for x in graph['edges'] if x['confidence'] == 'high')
        self.stdout.write(f"edges: {len(graph['edges'])} learned, {high} on the process skeleton")
        o = e['overall']
        self.stdout.write(f"{o['cases']} simulated faults: graph top-1 {o['graph_top1']:.0%} top-3 {o['graph_top3']:.0%}; "
                          f"baseline top-1 {o['baseline_top1']:.0%} top-3 {o['baseline_top3']:.0%}; "
                          f"false alarms on normal windows {e['false_alarm_rate']:.0%}")
        if options['check']:
            return
        sha = learn.save(graph)
        self.stdout.write(f'written {learn.GRAPH} sha256 {sha}')
