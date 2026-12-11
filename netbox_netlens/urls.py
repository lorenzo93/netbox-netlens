from django.urls import path

from . import views

urlpatterns = [
    path('', views.TopologyView.as_view(), name='topology'),
]
