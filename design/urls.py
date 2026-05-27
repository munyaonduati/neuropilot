from django.urls import path
from . import views

urlpatterns = [
    # Home and Authentication
    path('', views.home, name='home'),
    path('register/', views.register, name='register'),
    path('login/', views.login_view, name='login'),
    path('otp/', views.otp_verify, name='otp_verify'),
    path('otp/resend/', views.resend_otp, name='resend_otp'),
    path('logout/', views.logout_view, name='logout'),
    
    # Dashboard
    path('dashboard/', views.dashboard, name='dashboard'),
    path('projects/', views.view_projects, name='view_projects'),
    
    # Design Editor
    path('design-editor/', views.design_editor, name='design_editor'),
    
    # Assessment URLs - NEW
    path('assessment/', views.assessment_form, name='assessment_form'),
    path('assessment/save/', views.save_assessment, name='save_assessment'),
    path('profile/view/', views.view_profile, name='view_profile'),
    
    # Design Save/Load APIs
    path('api/design/save/', views.save_design, name='save_design'),
    path('api/design/load/<int:design_id>/', views.load_design, name='load_design'),
    path('api/design/list/', views.list_designs, name='list_designs'),
    path('api/design/delete/<int:design_id>/', views.delete_design, name='delete_design'),
    path('api/design/update-status/<int:design_id>/', views.update_design_status, name='update_design_status'),
    
    # Chat API
    path('api/chat/', views.chat_with_ai, name='chat_with_ai'),
    
    # Productivity Report
    path('projects/report/<int:design_id>/', views.view_productivity_report, name='view_productivity_report'),
]