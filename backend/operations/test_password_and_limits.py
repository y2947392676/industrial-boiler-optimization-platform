"""Web password change and reset, per-account sign-in budget and the trusted-proxy client address (2026-11-24)."""
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase, TestCase, override_settings

from config.site import DEFAULTS, site_settings
from operations.models import AuditEvent, LoginAttempt

User = get_user_model()
GOOD = 'Plant-room-2026!x'
NEW = 'Another-valve-77?'
PROXY_SITE = {**DEFAULTS, 'factory_mode': True, 'trusted_proxies': ['10.9.0.1']}


def csrf(client):
    return client.get('/api/ops/session/').json()['csrf_token']


def post(client, path, data, **extra):
    return client.post(path, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=csrf(client), **extra)


class PasswordTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('pw-admin', password=GOOD, is_superuser=True, is_staff=True)
        self.viewer = User.objects.create_user('pw-viewer', password=GOOD)
        self.viewer.groups.add(Group.objects.get_or_create(name='viewer')[0])
        self.operator = User.objects.create_user('pw-operator', password=GOOD, is_staff=True)

    def signed_in(self, user):
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        return client

    def test_viewer_changes_own_password_and_other_sessions_end(self):
        mine, other = self.signed_in(self.viewer), self.signed_in(self.viewer)
        response = post(mine, '/api/ops/password/', {'current_password': GOOD, 'new_password': NEW})
        self.assertEqual(response.status_code, 200, response.content)
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.check_password(NEW))
        self.assertEqual(mine.get('/api/ops/session/').json()['user']['username'], 'pw-viewer')
        self.assertIsNone(other.get('/api/ops/session/').json()['user'])
        self.assertTrue(AuditEvent.objects.filter(action='account.password_change', target=str(self.viewer.pk)).exists())

    def test_wrong_current_password_weak_new_password_and_csrf(self):
        client = self.signed_in(self.viewer)
        wrong = post(client, '/api/ops/password/', {'current_password': 'not-it', 'new_password': NEW})
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.json()['field_errors'], {'current_password': ['invalid_current_password']})
        weak = post(client, '/api/ops/password/', {'current_password': GOOD, 'new_password': '1234567890'})
        self.assertEqual(weak.status_code, 400)
        self.assertIn('new_password', weak.json()['field_errors'])
        no_token = client.post('/api/ops/password/', json.dumps({'current_password': GOOD, 'new_password': NEW}), content_type='application/json')
        self.assertEqual(no_token.status_code, 403)
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.check_password(GOOD))
        self.assertEqual(Client(enforce_csrf_checks=True).post('/api/ops/password/', '{}', content_type='application/json').status_code, 401)

    def test_current_password_guesses_use_the_sign_in_budget(self):
        client = self.signed_in(self.viewer)
        statuses = [post(client, '/api/ops/password/', {'current_password': 'guess-%d' % i, 'new_password': NEW},
                         REMOTE_ADDR='10.1.2.3').status_code for i in range(11)]
        self.assertEqual(statuses[:10], [400] * 10)
        self.assertEqual(statuses[10], 429)

    def test_admin_resets_a_password_and_ends_that_accounts_sessions(self):
        target = self.signed_in(self.operator)
        admin = self.signed_in(self.admin)
        response = post(admin, '/api/ops/users/%d/password/' % self.operator.pk, {'password': NEW})
        self.assertEqual(response.status_code, 200, response.content)
        self.operator.refresh_from_db()
        self.assertTrue(self.operator.check_password(NEW))
        self.assertIsNone(target.get('/api/ops/session/').json()['user'])
        self.assertEqual(admin.get('/api/ops/session/').json()['user']['username'], 'pw-admin')
        event = AuditEvent.objects.get(action='account.password_reset')
        self.assertEqual(event.details, {'username': 'pw-operator'})
        self.assertNotIn(NEW, json.dumps(list(AuditEvent.objects.values('details'))))

    def test_reset_is_admin_only_and_validated(self):
        operator = self.signed_in(self.operator)
        self.assertEqual(post(operator, '/api/ops/users/%d/password/' % self.viewer.pk, {'password': NEW}).status_code, 403)
        admin = self.signed_in(self.admin)
        self.assertEqual(post(admin, '/api/ops/users/999999/password/', {'password': NEW}).status_code, 404)
        weak = post(admin, '/api/ops/users/%d/password/' % self.viewer.pk, {'password': 'pw-viewer1'})
        self.assertEqual(weak.status_code, 400)
        self.assertIn('password', weak.json()['field_errors'])
        self.assertEqual(post(admin, '/api/ops/users/%d/password/' % self.viewer.pk, {'password': NEW, 'role': 'admin'}).status_code, 400)


class SignInBudgetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('budget-user', password=GOOD)

    def sign_in(self, password, **extra):
        return Client().post('/api/ops/login/', json.dumps({'username': 'budget-user', 'password': password}),
                             content_type='application/json', **extra).status_code

    def test_one_account_is_limited_across_many_addresses_but_not_on_this_computer(self):
        statuses = [self.sign_in('wrong', REMOTE_ADDR='10.2.0.%d' % (i + 1)) for i in range(20)]
        self.assertEqual(statuses, [401] * 20)
        self.assertEqual(self.sign_in(GOOD, REMOTE_ADDR='10.2.1.1'), 429)
        # Another account is unaffected, and the platform computer itself can still sign in.
        self.assertEqual(self.sign_in(GOOD, REMOTE_ADDR='127.0.0.1'), 200)

    def test_loopback_failures_do_not_lock_the_account_for_others(self):
        for i in range(9):
            self.assertEqual(self.sign_in('wrong', REMOTE_ADDR='127.0.0.1'), 401)
        for i in range(11):
            self.assertEqual(self.sign_in('wrong', REMOTE_ADDR='10.3.0.%d' % (i + 1)), 401)
        self.assertEqual(self.sign_in(GOOD, REMOTE_ADDR='10.3.1.1'), 200)

    @override_settings(SITE=PROXY_SITE)
    def test_trusted_proxy_counts_each_computer_separately(self):
        for i in range(10):
            self.assertEqual(self.sign_in('wrong', REMOTE_ADDR='10.9.0.1', HTTP_X_FORWARDED_FOR='10.4.0.1'), 401)
        self.assertEqual(self.sign_in(GOOD, REMOTE_ADDR='10.9.0.1', HTTP_X_FORWARDED_FOR='10.4.0.1'), 429)
        self.assertEqual(self.sign_in(GOOD, REMOTE_ADDR='10.9.0.1', HTTP_X_FORWARDED_FOR='10.4.0.2'), 200)
        self.assertEqual(set(LoginAttempt.objects.values_list('address', flat=True)), {'10.4.0.1', '10.4.0.2'})

    @override_settings(SITE=PROXY_SITE)
    def test_forwarded_header_from_other_senders_is_ignored(self):
        self.sign_in('wrong', REMOTE_ADDR='10.5.0.1', HTTP_X_FORWARDED_FOR='10.6.0.9')
        # A spoofed chain through the proxy: only the rightmost untrusted hop counts.
        self.sign_in('wrong', REMOTE_ADDR='10.9.0.1', HTTP_X_FORWARDED_FOR='127.0.0.1, 10.7.0.3')
        self.assertEqual(set(LoginAttempt.objects.values_list('address', flat=True)), {'10.5.0.1', '10.7.0.3'})

    @override_settings(SITE=PROXY_SITE)
    def test_setup_through_the_proxy_needs_a_local_client(self):
        User.objects.all().delete()
        client = Client(enforce_csrf_checks=True)
        token = csrf(client)
        response = client.post('/api/ops/setup/', json.dumps({'username': 'first', 'password': GOOD}), content_type='application/json',
                               HTTP_X_CSRFTOKEN=token, REMOTE_ADDR='10.9.0.1', HTTP_X_FORWARDED_FOR='10.8.0.4')
        self.assertEqual(response.json()['error'], 'setup_loopback_only')


class TrustedProxySettingTests(SimpleTestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'site.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            with patch.dict(os.environ, {'BOILER_SITE_CONFIG': str(path)}):
                return site_settings(folder)

    def test_trusted_proxies_need_factory_mode_and_ip_addresses(self):
        self.assertEqual(self.load({'factory_mode': True, 'trusted_proxies': ['10.9.0.1']})['trusted_proxies'], ['10.9.0.1'])
        for bad in ({'trusted_proxies': ['10.9.0.1']}, {'factory_mode': True, 'trusted_proxies': ['proxy-host']},
                    {'factory_mode': True, 'trusted_proxies': '10.9.0.1'}):
            with self.subTest(bad=bad), self.assertRaises(ImproperlyConfigured):
                self.load(bad)
