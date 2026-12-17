from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    path('', views.landing, name='landing'),
    path('my/', views.poll_list, name='poll_list'),
    path('register/', views.register, name='register'),
    path('login/', auth_views.LoginView.as_view(
        template_name='polls/login.html',
        authentication_form=views.CustomAuthenticationForm
    ), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),

    path('catalog/', views.poll_catalog, name='poll_catalog'),
    path('polls/create/', views.poll_create, name='poll_create'),
    path('polls/<int:pk>/edit/', views.poll_edit, name='poll_edit'),
    path('polls/<int:pk>/delete/', views.poll_delete, name='poll_delete'),
    path('polls/<int:pk>/publish/', views.poll_publish, name='poll_publish'),
    path('polls/<int:pk>/close/', views.poll_close, name='poll_close'),
    path('polls/<int:pk>/copy/', views.poll_copy, name='poll_copy'),
    path('polls/<int:pk>/results/', views.poll_results, name='poll_results'),

    path('polls/<int:poll_pk>/questions/<int:q_pk>/edit/', views.question_edit, name='question_edit'),
    path('polls/<int:poll_pk>/questions/<int:q_pk>/delete/', views.question_delete, name='question_delete'),

    path('answers/<int:answer_id>/grade/', views.grade_answer, name='grade_answer'),
    path('p/<slug:slug>/', views.poll_take, name='poll_take'),
]
