from concurrent.futures import ThreadPoolExecutor
import json
from django.contrib.auth import get_user_model
from django.db import close_old_connections,connections,connection
from django.test import Client,TransactionTestCase
from operations.models import LoginAttempt


class LoginReservationTests(TransactionTestCase):
    def test_parallel_failures_reserve_at_most_ten_password_checks(self):
        if connection.vendor=='sqlite' and 'memory' in str(connection.settings_dict['NAME']):
            self.skipTest('Shared-cache SQLite does not wait on table locks; covered by file-backed HTTP and MySQL checks.')
        get_user_model().objects.create_user(username='login-limit-audit',password='Isolated-Only-2026!')
        def attempt(index):
            close_old_connections()
            try:
                return Client().post('/api/ops/login/',json.dumps({'username':'login-limit-audit','password':'wrong'}),
                    content_type='application/json',REMOTE_ADDR='127.0.0.71').status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=18) as pool:statuses=list(pool.map(attempt,range(18)))
        self.assertEqual(statuses.count(401),10,statuses)
        self.assertEqual(statuses.count(429),8,statuses)
        self.assertEqual(LoginAttempt.objects.filter(address='127.0.0.71',success=False).count(),10)
