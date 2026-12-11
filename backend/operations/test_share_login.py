import tempfile
from pathlib import Path

from django.test import TestCase, override_settings

from .permissions import role_for
from django.contrib.auth import get_user_model

TOKEN = 'a' * 64


class ShareLoginTests(TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        share = Path(self.folder.name) / 'tmp' / 'share'
        share.mkdir(parents=True)
        (share / 'share-token').write_text(TOKEN, encoding='utf-8')
        override = override_settings(PROJECT_DIR=Path(self.folder.name))
        override.enable()
        self.addCleanup(override.disable)

    def test_matching_token_signs_in_share_operator(self):
        body = self.client.get('/api/ops/session/', HTTP_X_BOILER_SHARE=TOKEN).json()
        self.assertEqual(body['user']['username'], 'share-operator')
        self.assertEqual(body['user']['role'], 'operator')
        user = get_user_model().objects.get(username='share-operator')
        self.assertFalse(user.has_usable_password())
        self.assertEqual(role_for(user), 'operator')

    def test_wrong_or_missing_token_stays_anonymous(self):
        self.assertIsNone(self.client.get('/api/ops/session/', HTTP_X_BOILER_SHARE='b' * 64).json()['user'])
        self.assertIsNone(self.client.get('/api/ops/session/').json()['user'])

    def test_no_token_file_means_no_sign_in(self):
        (Path(self.folder.name) / 'tmp' / 'share' / 'share-token').unlink()
        self.assertIsNone(self.client.get('/api/ops/session/', HTTP_X_BOILER_SHARE=TOKEN).json()['user'])
