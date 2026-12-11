from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

from netbox_netlens.models import SavedLayout


class SavedLayoutModelTest(TestCase):
    def test_one_row_per_user_view(self):
        user = get_user_model().objects.create_user(username='u1', password='x')
        SavedLayout.objects.create(user=user, view='physical', positions={'device:1': [0, 0]})
        SavedLayout.objects.create(user=user, view='logical', positions={})
        self.assertEqual(SavedLayout.objects.count(), 2)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SavedLayout.objects.create(user=user, view='physical', positions={})
