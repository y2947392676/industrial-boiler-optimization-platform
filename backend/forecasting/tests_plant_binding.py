from django.test import TestCase

from industrial.models import DataSource
from .views import _source


class PlantBindingTests(TestCase):
    def source(self, nature, metadata):
        return DataSource.objects.create(key=f'b-{nature}-{len(metadata)}', name='B', nature=nature, metadata=metadata)

    def test_binding_is_passed_for_any_nature(self):
        row = self.source('public_measured', {'plant_binding': {'fire1': 'Burner'}, 'raw_files': {'x': 1}})
        self.assertEqual(_source(row)['metadata'], {'plant_binding': {'fire1': 'Burner'}})

    def test_replay_keeps_its_allowlist(self):
        row = self.source('replay', {'variant': 'demo', 'secret': 'no'})
        self.assertEqual(set(_source(row)['metadata']), {'replay_of', 'variant', 'notify', 'synthetic_faults'})

    def test_malformed_binding_is_dropped(self):
        row = self.source('public_measured', {'plant_binding': {'k': 3, 'x' * 90: 'Burner'}})
        self.assertEqual(_source(row)['metadata'], {})
        row = self.source('simulated', {'plant_binding': ['Burner']})
        self.assertEqual(_source(row)['metadata'], {})
