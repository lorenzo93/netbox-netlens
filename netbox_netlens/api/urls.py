from django.urls import path

from . import views

urlpatterns = [
    path('graph/', views.GraphView.as_view(), name='graph'),
    path('layouts/<str:view>/', views.LayoutView.as_view(), name='layouts'),
    path('preferences/', views.PreferencesView.as_view(), name='preferences'),
]
