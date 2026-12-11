from django.conf import settings
from django.db import models


class SavedLayout(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    view = models.CharField(max_length=16, choices=[('physical', 'Physical'), ('logical', 'Logical')])
    positions = models.JSONField(default=dict)   # {"device:12": [x, y], ...}
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'view'], name='netlens_layout_user_view')]
        permissions = [('view_topology', 'Can view NetLens topology')]
