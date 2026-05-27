from datetime import datetime
from datetime import datetime
from django.core.mail import send_mail
from django.conf import settings
import random
import json
import logging
from django.shortcuts import render, redirect
from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login, logout, get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from design.models import CognitiveProfile, DesignSession, Design

# Set up logger
logger = logging.getLogger(__name__)


def _send_otp_email(request, user, otp):
    """Send OTP email and fail if delivery attempt fails."""
    subject = "Your Login OTP"
    message = (
        f"Hello {user.username},\n\n"
        f"Your One-Time Password (OTP) is: {otp}\n\n"
        "If you didn't request this, please ignore this email."
    )
    from_email = settings.DEFAULT_FROM_EMAIL
    recipient_list = [user.email]

    try:
        sent_count = send_mail(subject, message, from_email, recipient_list, fail_silently=False)
        logger.info("OTP email send_mail result=%s to=%s user=%s", sent_count, user.email, user.username)
        messages.info(request, "An OTP has been sent to your email address.")
        return True
    except Exception as e:
        logger.exception("Error sending OTP email for user %s: %s", user.username, e)
        messages.error(request, "Error sending OTP. Please try again.")
        return False


def home(request):
    return render(request, 'design/home.html')


def register(request):
    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        email = (request.POST.get('email') or '').strip().lower()
        password1 = request.POST.get('password1')
        password2 = request.POST.get('password2')

        if not email:
            messages.error(request, "Email is required.")
            return redirect('register')

        if password1 != password2:
            messages.error(request, "Passwords do not match.")
            return redirect('register')

        if User.objects.filter(username=username).exists():
            messages.error(request, "Username already taken.")
            return redirect('register')

        user = User.objects.create_user(username=username, email=email, password=password1)
        user.save()
        messages.success(request, "Account created successfully. You can now log in.")
        return redirect('login')

    return render(request, 'design/register.html')


def login_view(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)

        if user is not None:
            if not user.email:
                messages.error(request, "This account has no email address. Please contact support or register again.")
                return redirect('login')

            # Generate OTP
            otp = random.randint(100000, 999999)
            request.session['otp'] = otp
            request.session['temp_user_id'] = user.id
            request.session['otp_email'] = user.email
            request.session['otp_last_sent_at'] = timezone.now().isoformat()

            if not _send_otp_email(request, user, otp):
                return redirect('login')

            return redirect('otp_verify')
        else:
            messages.error(request, "Invalid username or password.")
            return redirect('login')

    return render(request, 'design/login.html')


def otp_verify(request):
    if 'otp' not in request.session:
        messages.error(request, "Session expired. Please log in again.")
        return redirect('login')

    if request.method == 'POST':
        entered_otp = request.POST.get('otp')
        stored_otp = str(request.session.get('otp'))

        if entered_otp == stored_otp:
            user_id = request.session.get('temp_user_id')
            User = get_user_model()
            user = User.objects.get(id=user_id)
            login(request, user)

            # Clean up session
            request.session.pop('otp', None)
            request.session.pop('temp_user_id', None)
            request.session.pop('otp_email', None)
            request.session.pop('otp_last_sent_at', None)

            messages.success(request, "OTP verified successfully!")
            
            # Redirect new users to assessment form if they haven't completed it
            try:
                CognitiveProfile.objects.get(user=user)
                return redirect('dashboard')
            except CognitiveProfile.DoesNotExist:
                messages.info(request, "Welcome! Please complete your cognitive profile assessment to get started.")
                return redirect('assessment_form')
        else:
            messages.error(request, "Invalid OTP. Try again.")

    return render(request, 'design/otp.html', {'otp_email': request.session.get('otp_email', '')})


def resend_otp(request):
    """Resend OTP with cooldown to prevent spam."""
    if 'otp' not in request.session or 'temp_user_id' not in request.session:
        messages.error(request, "Session expired. Please log in again.")
        return redirect('login')

    user_id = request.session.get('temp_user_id')
    UserModel = get_user_model()
    try:
        user = UserModel.objects.get(id=user_id)
    except UserModel.DoesNotExist:
        messages.error(request, "User not found. Please log in again.")
        return redirect('login')

    if not user.email:
        messages.error(request, "This account has no email address. Please contact support or register again.")
        return redirect('login')

    cooldown_seconds = 60
    last_sent_raw = request.session.get('otp_last_sent_at')
    if last_sent_raw:
        last_sent_dt = parse_datetime(last_sent_raw)
        if last_sent_dt is not None:
            if timezone.is_naive(last_sent_dt):
                last_sent_dt = timezone.make_aware(last_sent_dt, timezone.get_current_timezone())
            elapsed_seconds = (timezone.now() - last_sent_dt).total_seconds()
            if elapsed_seconds < cooldown_seconds:
                wait_seconds = int(cooldown_seconds - elapsed_seconds)
                messages.warning(request, f"Please wait {wait_seconds} seconds before requesting another OTP.")
                return redirect('otp_verify')

    otp = random.randint(100000, 999999)
    request.session['otp'] = otp
    request.session['otp_email'] = user.email
    request.session['otp_last_sent_at'] = timezone.now().isoformat()

    if _send_otp_email(request, user, otp):
        messages.success(request, "A new OTP has been sent.")

    return redirect('otp_verify')


@login_required(login_url='login')
def dashboard(request):
    user = request.user
    
    # Check if user has completed cognitive profile
    has_profile = False
    try:
        profile = CognitiveProfile.objects.get(user=user)
        has_profile = True
    except CognitiveProfile.DoesNotExist:
        profile = None
    
    # Get user's projects
    all_projects = Design.objects.filter(user=user)
    ongoing_projects = all_projects.filter(status='ongoing')[:5]  # Latest 5
    completed_projects = all_projects.filter(status='completed')[:5]  # Latest 5
    
    context = {
        'user': user,
        'has_profile': has_profile,
        'profile': profile,
        'ongoing_projects': ongoing_projects,
        'completed_projects': completed_projects,
        'total_projects': all_projects.count(),
        'ongoing_count': all_projects.filter(status='ongoing').count(),
        'completed_count': all_projects.filter(status='completed').count(),
    }
    return render(request, 'design/dashboard.html', context)


def logout_view(request):
    logout(request)
    messages.info(request, "You've been logged out.")
    return redirect('login')


@login_required(login_url='login')
def view_projects(request):
    """View all user projects with filtering"""
    user = request.user
    status_filter = request.GET.get('status', 'all')  # all, ongoing, completed
    
    # Get all projects
    projects = Design.objects.filter(user=user)
    
    # Apply status filter
    if status_filter == 'ongoing':
        projects = projects.filter(status='ongoing')
    elif status_filter == 'completed':
        projects = projects.filter(status='completed')
    
    # Get counts
    all_count = Design.objects.filter(user=user).count()
    ongoing_count = Design.objects.filter(user=user, status='ongoing').count()
    completed_count = Design.objects.filter(user=user, status='completed').count()
    
    context = {
        'projects': projects,
        'status_filter': status_filter,
        'all_count': all_count,
        'ongoing_count': ongoing_count,
        'completed_count': completed_count,
    }
    return render(request, 'design/projects.html', context)


@login_required(login_url='login')
def design_editor(request):
    """Main design editor view with Neuropilot ML integration"""
    
    # Check if user has completed cognitive profile assessment
    try:
        profile = CognitiveProfile.objects.get(user=request.user)
    except CognitiveProfile.DoesNotExist:
        messages.warning(request, "Please complete your cognitive profile assessment first to get personalized AI assistance.")
        return redirect('assessment_form')
    
    context = {
        'user': request.user,
        'profile': profile,
        'project_name': 'New Project',
    }
    return render(request, 'design/design_editor.html', context)


# ============================================
# ASSESSMENT VIEWS
# ============================================

@login_required(login_url='login')
def assessment_form(request):
    """Display the cognitive profile assessment form"""
    try:
        profile = CognitiveProfile.objects.get(user=request.user)
        messages.info(request, "You already have a cognitive profile. You can update it below.")
    except CognitiveProfile.DoesNotExist:
        profile = None
    
    context = {
        'profile': profile,
        'user': request.user
    }
    return render(request, 'design/assessment.html', context)


@login_required(login_url='login')
def save_assessment(request):
    """Save or update the user's cognitive profile"""
    if request.method != 'POST':
        return redirect('assessment_form')
    
    try:
        # Get or create profile
        profile, created = CognitiveProfile.objects.get_or_create(user=request.user)
        
        # Basic Information
        profile.disability_type = request.POST.get('disability_type')
        profile.severity = request.POST.get('severity')
        profile.diagnosed = request.POST.get('diagnosed') == 'true'
        
        # ADHD Challenges
        adhd_challenges = {
            'focus_difficulty': request.POST.get('adhd_focus_difficulty') == 'true',
            'impulsivity': request.POST.get('adhd_impulsivity') == 'true',
            'hyperactivity': request.POST.get('adhd_hyperactivity') == 'true',
            'time_management': request.POST.get('adhd_time_management') == 'true',
            'organization': request.POST.get('adhd_organization') == 'true',
        }
        profile.adhd_challenges = adhd_challenges
        
        # Dyslexia Challenges
        dyslexia_challenges = {
            'reading_difficulty': request.POST.get('dyslexia_reading_difficulty') == 'true',
            'letter_confusion': request.POST.get('dyslexia_letter_confusion') == 'true',
            'word_spacing': request.POST.get('dyslexia_word_spacing') == 'true',
            'line_tracking': request.POST.get('dyslexia_line_tracking') == 'true',
        }
        profile.dyslexia_challenges = dyslexia_challenges
        
        # Visual Preferences
        profile.prefers_high_contrast = request.POST.get('prefers_high_contrast') == 'true'
        profile.prefers_large_fonts = request.POST.get('prefers_large_fonts') == 'true'
        profile.prefers_dyslexia_font = request.POST.get('prefers_dyslexia_font') == 'true'
        profile.sensitive_to_animations = request.POST.get('sensitive_to_animations') == 'true'
        profile.sensitive_to_bright_colors = request.POST.get('sensitive_to_bright_colors') == 'true'
        
        # Interface Preferences
        profile.prefers_simple_layouts = request.POST.get('prefers_simple_layouts') == 'true'
        profile.needs_frequent_breaks = request.POST.get('needs_frequent_breaks') == 'true'
        profile.prefers_step_by_step_guidance = request.POST.get('prefers_step_by_step_guidance') == 'true'
        profile.prefers_voice_feedback = request.POST.get('prefers_voice_feedback') == 'true'
        
        # Working Style
        profile.typical_work_duration = int(request.POST.get('typical_work_duration', 30))
        profile.best_time_of_day = request.POST.get('best_time_of_day', 'morning')
        
        # Additional Notes
        profile.additional_needs = request.POST.get('additional_needs', '')
        
        # Save the profile
        profile.save()
        
        # Success message
        if created:
            messages.success(request, "✅ Cognitive profile created successfully! Neuropilot is now personalized for you.")
        else:
            messages.success(request, "✅ Cognitive profile updated successfully!")
        
        # Redirect to design editor
        return redirect('design_editor')
        
    except Exception as e:
        messages.error(request, f"Error saving profile: {str(e)}")
        return redirect('assessment_form')


@login_required(login_url='login')
def view_profile(request):
    """View existing cognitive profile"""
    try:
        profile = CognitiveProfile.objects.get(user=request.user)
        
        context = {
            'profile': profile,
            'user': request.user
        }
        return render(request, 'design/profile_view.html', context)
        
    except CognitiveProfile.DoesNotExist:
        messages.warning(request, "Please complete the assessment form first.")
        return redirect('assessment_form')


# ============================================
# DESIGN SAVE/LOAD API VIEWS
# ============================================

@csrf_exempt
@login_required(login_url='login')
@require_http_methods(["POST"])
def save_design(request):
    """Save design canvas data"""
    try:
        from django.utils import timezone
        data = json.loads(request.body)
        title = data.get('title', 'Untitled Design')
        canvas_data = data.get('canvas_data', {})
        status = data.get('status', 'ongoing')  # Get status, default to ongoing
        design_id = data.get('design_id')  # For updating existing design
        session_start_time = data.get('session_start_time')  # Session start timestamp
        productivity_data = data.get('productivity_data', {})  # Productivity tracking data
        
        def store_productivity_metadata(design_obj, pdata):
            if not pdata:
                return
            if not isinstance(design_obj.data, dict):
                design_obj.data = {'canvas': design_obj.data}
            design_obj.data['_productivity_data'] = pdata

        if design_id:
            # Update existing design
            design = Design.objects.get(id=design_id, user=request.user)
            design.title = title
            existing_data = design.data if isinstance(design.data, dict) else {}
            design.data = existing_data if isinstance(existing_data, dict) else {}
            design.data['canvas'] = canvas_data
            if '_productivity_data' not in design.data:
                design.data['_productivity_data'] = {}
            if status in ['ongoing', 'completed']:
                design.status = status
            # Set session start time if not already set
            if session_start_time and not design.session_start_time:
                try:
                    from datetime import datetime
                    design.session_start_time = datetime.fromtimestamp(session_start_time / 1000, tz=timezone.utc)
                except:
                    pass
            store_productivity_metadata(design, productivity_data)
            design.save()
        else:
            # Create new design
            session_start = None
            if session_start_time:
                try:
                    from datetime import datetime
                    session_start = datetime.fromtimestamp(session_start_time / 1000, tz=timezone.utc)
                except:
                    pass
            
            design = Design.objects.create(
                user=request.user,
                title=title,
                data={
                    'canvas': canvas_data,
                    '_productivity_data': {}
                },
                status=status if status in ['ongoing', 'completed'] else 'ongoing',
                session_start_time=session_start or timezone.now()
            )
            store_productivity_metadata(design, productivity_data)
            design.save()
        
        return JsonResponse({
            'success': True,
            'design_id': design.id,
            'message': 'Design saved successfully'
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)


@login_required(login_url='login')
@require_http_methods(["GET"])
def load_design(request, design_id):
    """Load design canvas data"""
    try:
        design = Design.objects.get(id=design_id, user=request.user)
        canvas_payload = design.data if isinstance(design.data, dict) else {'canvas': design.data}
        canvas_data = canvas_payload.get('canvas', {})
        
        return JsonResponse({
            'success': True,
            'design': {
                'id': design.id,
                'title': design.title,
                'data': canvas_data,
                'created_at': design.created_at.isoformat(),
                'updated_at': design.updated_at.isoformat()
            }
        })
        
    except Design.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Design not found'
        }, status=404)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)


@login_required(login_url='login')
@require_http_methods(["GET"])
def list_designs(request):
    """List all user's designs"""
    try:
        designs = Design.objects.filter(user=request.user).order_by('-updated_at')
        
        designs_list = [{
            'id': d.id,
            'title': d.title,
            'created_at': d.created_at.isoformat(),
            'updated_at': d.updated_at.isoformat()
        } for d in designs]
        
        return JsonResponse({
            'success': True,
            'designs': designs_list
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)


@csrf_exempt
@login_required(login_url='login')
@require_http_methods(["DELETE"])
def delete_design(request, design_id):
    """Delete a design"""
    try:
        design = Design.objects.get(id=design_id, user=request.user)
        design.delete()
        
        return JsonResponse({
            'success': True,
            'message': 'Design deleted successfully'
        })
        
    except Design.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Design not found'
        }, status=404)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)


@csrf_exempt
@login_required(login_url='login')
@require_http_methods(["POST"])
def update_design_status(request, design_id):
    """Update design status (ongoing/completed) and generate productivity report if completed"""
    try:
        from django.utils import timezone
        data = json.loads(request.body)
        status = data.get('status', 'ongoing')
        
        if status not in ['ongoing', 'completed']:
            return JsonResponse({
                'success': False,
                'error': 'Invalid status. Must be "ongoing" or "completed"'
            }, status=400)
        
        design = Design.objects.get(id=design_id, user=request.user)
        old_status = design.status
        design.status = status
        
        # Generate productivity report when marking as completed
        if status == 'completed' and (not design.productivity_report or old_status != 'completed'):
            # Try to get report_data from request first, then from stored productivity_data
            report_data = data.get('report_data', {})
            
            # Persist the latest productivity data for future use
            if not isinstance(design.data, dict):
                design.data = {'canvas': design.data}
            design.data['_productivity_data'] = report_data or design.data.get('_productivity_data', {})
            
            # If no report_data in request, try to get from stored productivity_data
            if not report_data or not any(report_data.values()):
                stored_data = design.data.get('_productivity_data', {}) if isinstance(design.data, dict) else {}
                if stored_data:
                    report_data = stored_data
            
            # If still no data, use defaults
            if not report_data or not any(report_data.values()):
                report_data = {
                    'hesitation_count': 0,
                    'suggestions_offered': [],
                    'suggestions_applied': [],
                    'total_interactions': 0,
                    'tools_used': []
                }
            
            productivity_report = generate_productivity_report(design, report_data)
            design.productivity_report = productivity_report
        
        design.save()
        
        return JsonResponse({
            'success': True,
            'message': f'Design status updated to {status}',
            'status': status
        })
        
    except Design.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Design not found'
        }, status=404)
    except Exception as e:
        logger.error(f"Error updating design status: {e}")
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)


def generate_productivity_report(design, report_data):
    """Generate productivity report for a completed design"""
    from django.utils import timezone
    from datetime import timedelta
    
    logger.info(f"Generating productivity report for design {design.id}")
    logger.info(f"Report data received: {report_data}")
    
    # Calculate duration
    session_start = design.session_start_time or design.created_at
    if isinstance(session_start, str):
        parsed = parse_datetime(session_start)
        if parsed is None:
            try:
                parsed = datetime.fromisoformat(session_start)
            except Exception:
                parsed = None
        if parsed is not None:
            session_start = parsed
    if timezone.is_naive(session_start):
        session_start = timezone.make_aware(session_start, timezone.get_current_timezone())
    session_end = timezone.now()
    duration_seconds = (session_end - session_start).total_seconds()
    duration_minutes = round(duration_seconds / 60, 2)
    duration_hours = round(duration_seconds / 3600, 2)
    
    # Extract report data from frontend
    hesitation_count = report_data.get('hesitation_count', 0) or 0
    suggestions_offered = report_data.get('suggestions_offered', []) or []
    suggestions_applied = report_data.get('suggestions_applied', []) or []
    total_interactions = report_data.get('total_interactions', 0) or 0
    tools_used = report_data.get('tools_used', []) or []
    
    logger.info(f"Extracted: hesitation_count={hesitation_count}, suggestions_offered={len(suggestions_offered)}, suggestions_applied={len(suggestions_applied)}, total_interactions={total_interactions}, tools_used={len(tools_used)}")
    
    # Calculate metrics
    suggestions_offered_count = len(suggestions_offered)
    suggestions_applied_count = len(suggestions_applied)
    acceptance_rate = round((suggestions_applied_count / suggestions_offered_count * 100) if suggestions_offered_count > 0 else 0, 2)
    
    report = {
        'generated_at': timezone.now().isoformat(),
        'session_start': session_start.isoformat(),
        'session_end': session_end.isoformat(),
        'duration': {
            'seconds': round(duration_seconds, 2),
            'minutes': duration_minutes,
            'hours': duration_hours,
            'formatted': format_duration(duration_seconds)
        },
        'metrics': {
            'total_interactions': total_interactions,
            'hesitation_count': hesitation_count,
            'suggestions_offered': suggestions_offered_count,
            'suggestions_applied': suggestions_applied_count,
            'acceptance_rate': acceptance_rate,
            'tools_used_count': len(set(tools_used))
        },
        'suggestions': {
            'offered': suggestions_offered,
            'applied': suggestions_applied
        },
        'tools_used': list(set(tools_used)),
        'summary': {
            'productivity_score': calculate_productivity_score(
                duration_minutes, 
                hesitation_count, 
                acceptance_rate,
                total_interactions
            )
        }
    }
    
    return report


def format_duration(seconds):
    """Format duration in a human-readable format"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    
    if hours > 0:
        return f"{hours}h {minutes}m {secs}s"
    elif minutes > 0:
        return f"{minutes}m {secs}s"
    else:
        return f"{secs}s"


def calculate_productivity_score(duration_minutes, hesitation_count, acceptance_rate, total_interactions):
    """Calculate a productivity score (0-100)"""
    # Base score
    score = 100
    
    # Penalize for high hesitation count
    if hesitation_count > 0:
        hesitation_penalty = min(hesitation_count * 2, 30)
        score -= hesitation_penalty
    
    # Reward for high acceptance rate
    if acceptance_rate > 50:
        score += min((acceptance_rate - 50) / 2, 20)
    
    # Reward for good interaction-to-time ratio
    if duration_minutes > 0:
        interactions_per_minute = total_interactions / duration_minutes
        if interactions_per_minute > 2:
            score += min((interactions_per_minute - 2) * 5, 15)
    
    return max(0, min(100, round(score, 2)))


@login_required(login_url='login')
def view_productivity_report(request, design_id):
    """View productivity report for a design"""
    try:
        design = Design.objects.get(id=design_id, user=request.user)
        
        if not design.productivity_report:
            messages.warning(request, "No productivity report available for this design.")
            return redirect('view_projects')
        
        report = design.productivity_report or {}
        report_copy = report.copy()
        
        def _parse_dt(value):
            if not value:
                return None
            dt = parse_datetime(value)
            if dt is None:
                try:
                    dt = datetime.fromisoformat(value)
                except Exception:
                    return None
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            return dt
        
        report_copy['session_start_dt'] = _parse_dt(report.get('session_start'))
        report_copy['session_end_dt'] = _parse_dt(report.get('session_end'))
        
        context = {
            'design': design,
            'report': report_copy
        }
        
        return render(request, 'design/productivity_report.html', context)
        
    except Design.DoesNotExist:
        messages.error(request, "Design not found.")
        return redirect('view_projects')
    except Exception as e:
        logger.error(f"Error viewing productivity report: {e}")
        messages.error(request, "Error loading productivity report.")
        return redirect('view_projects')


# ============================================
# CHAT API VIEWS
# ============================================

@csrf_exempt
@login_required(login_url='login')
@require_http_methods(["POST"])
def chat_with_ai(request):
    """Chat with Neuropilot AI assistant"""
    try:
        data = json.loads(request.body)
        user_message = data.get('message', '')
        canvas_state = data.get('canvas_state', {})
        interaction_history = data.get('interaction_history', [])
        
        # Get user's cognitive profile for personalized responses
        profile_data = None
        try:
            profile = CognitiveProfile.objects.get(user=request.user)
            profile_data = profile.to_ml_features()
        except CognitiveProfile.DoesNotExist:
            pass
        
        # Generate AI response based on message and context
        ai_response = generate_ai_response(user_message, canvas_state, profile_data, interaction_history)
        
        # Log for debugging
        logger.info(f"AI Response: {ai_response}")
        logger.info(f"Commands: {ai_response.get('commands', []) if isinstance(ai_response, dict) else []}")
        
        # Handle both old string format and new dict format
        if isinstance(ai_response, dict):
            return JsonResponse({
                'success': True,
                'response': ai_response.get('response', ''),
                'commands': ai_response.get('commands', []),
                'suggestions': ai_response.get('suggestions', [])
            })
        else:
            # Legacy string format
            return JsonResponse({
                'success': True,
                'response': ai_response,
                'commands': []
            })
        
    except Exception as e:
        logger.error(f"Chat API error: {e}")
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)


def generate_ai_response(message, canvas_state, profile_data, interaction_history):
    """Generate AI response based on user message and context, returns dict with response and commands"""
    import re
    
    message_lower = message.lower()
    commands = []
    response_text = ""
    
    # Parse commands from message
    # Background color change
    if any(word in message_lower for word in ['background', 'bg']) and any(word in message_lower for word in ['change', 'set', 'make', 'color']):
        color_match = re.search(r'(?:#|color\s+)?([a-z]+|#[0-9a-fA-F]{6}|rgb\([^)]+\))', message, re.IGNORECASE)
        if color_match:
            color = color_match.group(1)
            color_map = {
                'red': '#ff0000', 'blue': '#0000ff', 'green': '#008000',
                'yellow': '#ffff00', 'white': '#ffffff', 'black': '#000000',
                'orange': '#ffa500', 'purple': '#800080', 'pink': '#ffc0cb'
            }
            color = color_map.get(color.lower(), color if color.startswith('#') or color.startswith('rgb') else '#ffffff')
            commands.append({'type': 'change_background', 'color': color})
            response_text = f"Changed background color to {color}"
    
    # Add text
    elif any(word in message_lower for word in ['add', 'create', 'write', 'say']) and 'text' in message_lower:
        text_match = re.search(r'text["\']?\s*:?\s*["\']?([^"\']+)["\']?', message, re.IGNORECASE) or \
                     re.search(r'say\s+["\']?([^"\']+)["\']?', message, re.IGNORECASE) or \
                     re.search(r'write\s+["\']?([^"\']+)["\']?', message, re.IGNORECASE)
        text = text_match.group(1).strip() if text_match else 'New text'
        vertical = None
        horizontal = None
        if any(word in message_lower for word in ['bottom', 'lower', 'footer']):
            vertical = 'bottom'
        elif any(word in message_lower for word in ['top', 'upper', 'header']):
            vertical = 'top'
        elif 'middle' in message_lower or 'center' in message_lower:
            vertical = 'center'
        if 'left' in message_lower:
            horizontal = 'left'
        elif 'right' in message_lower:
            horizontal = 'right'
        elif 'center' in message_lower:
            horizontal = 'center'
        position = None
        if vertical or horizontal:
            if vertical and horizontal:
                position = f"{vertical}-{horizontal}"
            else:
                position = vertical or horizontal
        commands.append({'type': 'add_text', 'text': text, 'position': position})
        response_text = f'Added text: "{text}"'
    
    # Add shapes
    elif any(word in message_lower for word in ['add', 'create', 'draw', 'make']) and \
         (any(word in message_lower for word in ['rectangle', 'square', 'circle', 'round', 'triangle', 'line']) or
          (' box ' in f' {message_lower} ')):
        shape_cmd = {'type': 'add_shape'}
        
        # Position detection
        vertical = None
        horizontal = None
        if any(word in message_lower for word in ['bottom', 'lower', 'footer']):
            vertical = 'bottom'
        elif any(word in message_lower for word in ['top', 'upper', 'header']):
            vertical = 'top'
        elif 'middle' in message_lower or 'center' in message_lower:
            vertical = 'center'
        if 'left' in message_lower:
            horizontal = 'left'
        elif 'right' in message_lower:
            horizontal = 'right'
        elif 'center' in message_lower:
            horizontal = 'center'
        
        if vertical or horizontal:
            if vertical and horizontal:
                shape_cmd['position'] = f"{vertical}-{horizontal}"
            else:
                shape_cmd['position'] = vertical or horizontal
        
        # Detect line direction
        if 'line' in message_lower:
            shape_cmd['shape'] = 'line'
            if 'vertical' in message_lower:
                shape_cmd['direction'] = 'vertical'
                response_text = "Added a vertical line to your canvas"
            elif 'horizontal' in message_lower:
                shape_cmd['direction'] = 'horizontal'
                response_text = "Added a horizontal line to your canvas"
            else:
                shape_cmd['direction'] = 'horizontal'
                response_text = "Added a line to your canvas"
        elif 'rectangle' in message_lower or 'square' in message_lower or 'box' in message_lower:
            shape_cmd['shape'] = 'rectangle'
            response_text = "Added a rectangle to your canvas"
        elif 'circle' in message_lower or 'round' in message_lower:
            shape_cmd['shape'] = 'circle'
            response_text = "Added a circle to your canvas"
        elif 'triangle' in message_lower:
            shape_cmd['shape'] = 'triangle'
            response_text = "Added a triangle to your canvas"
        
        # Check if color is specified in the same command
        color_match = re.search(r'(?:#|color\s+)?([a-z]+|#[0-9a-fA-F]{6}|rgb\([^)]+\))', message, re.IGNORECASE)
        if color_match:
            color = color_match.group(1)
            color_map = {
                'red': '#ff0000', 'blue': '#0000ff', 'green': '#008000',
                'yellow': '#ffff00', 'white': '#ffffff', 'black': '#000000',
                'orange': '#ffa500', 'purple': '#800080', 'pink': '#ffc0cb'
            }
            color = color_map.get(color.lower(), color if color.startswith('#') or color.startswith('rgb') else '#000000')
            
            shape_cmd['color'] = color
            shape_cmd['colorProperty'] = 'fill' if shape_cmd['shape'] != 'line' else 'stroke'
            response_text += f" in {color}"
        
        commands.append(shape_cmd)
    
    # Delete/Remove
    elif any(word in message_lower for word in ['delete', 'remove']):
        if any(word in message_lower for word in ['all', 'clear', 'everything', 'canvas']):
            commands.append({'type': 'clear_canvas'})
            response_text = "Cleared the canvas"
        else:
            commands.append({'type': 'delete_selected'})
            response_text = "Deleted selected object"
    
    # Select tool
    elif any(word in message_lower for word in ['select', 'use', 'switch', 'choose']) and 'tool' in message_lower:
        if 'pen' in message_lower or 'brush' in message_lower or 'draw' in message_lower:
            commands.append({'type': 'select_tool', 'tool': 'pen'})
            response_text = "Switched to pen tool"
        elif 'text' in message_lower:
            commands.append({'type': 'select_tool', 'tool': 'text'})
            response_text = "Switched to text tool"
        elif 'rectangle' in message_lower:
            commands.append({'type': 'select_tool', 'tool': 'rectangle'})
            response_text = "Switched to rectangle tool"
        elif 'circle' in message_lower:
            commands.append({'type': 'select_tool', 'tool': 'circle'})
            response_text = "Switched to circle tool"
    
    # Change color - enhanced to handle shape-specific coloring
    # More flexible parsing - just needs color word + color name, or shape + color
    elif (any(word in message_lower for word in ['color', 'colour', 'paint', 'make']) and 
          (any(word in message_lower for word in ['change', 'set', 'make', 'the', 'a']) or
           any(word in message_lower for word in ['red', 'blue', 'green', 'yellow', 'white', 'black', 'orange', 'purple', 'pink']) or
           '#' in message or 'rgb' in message_lower)) or \
         (any(word in message_lower for word in ['rectangle', 'circle', 'triangle', 'line', 'text']) and
          any(word in message_lower for word in ['red', 'blue', 'green', 'yellow', 'white', 'black', 'orange', 'purple', 'pink', 'color', 'colour'])):
        color_match = re.search(r'(?:#|color\s+)?([a-z]+|#[0-9a-fA-F]{6}|rgb\([^)]+\))', message, re.IGNORECASE)
        if color_match:
            color = color_match.group(1)
            color_map = {
                'red': '#ff0000', 'blue': '#0000ff', 'green': '#008000',
                'yellow': '#ffff00', 'white': '#ffffff', 'black': '#000000',
                'orange': '#ffa500', 'purple': '#800080', 'pink': '#ffc0cb'
            }
            color = color_map.get(color.lower(), color if color.startswith('#') or color.startswith('rgb') else '#000000')
            
            color_cmd = {'type': 'change_color', 'color': color}
            
            # Determine property (fill or stroke)
            if 'fill' in message_lower or 'background' in message_lower:
                color_cmd['property'] = 'fill'
            else:
                color_cmd['property'] = 'stroke'
            
            # Check if targeting specific shape
            if 'rectangle' in message_lower or 'square' in message_lower or 'box' in message_lower:
                color_cmd['targetShape'] = 'rectangle'
                response_text = f"Changed rectangle color to {color}"
            elif 'circle' in message_lower or 'round' in message_lower:
                color_cmd['targetShape'] = 'circle'
                response_text = f"Changed circle color to {color}"
            elif 'triangle' in message_lower:
                color_cmd['targetShape'] = 'triangle'
                response_text = f"Changed triangle color to {color}"
            elif 'line' in message_lower:
                color_cmd['targetShape'] = 'line'
                color_cmd['property'] = 'stroke'  # Lines use stroke
                response_text = f"Changed line color to {color}"
            elif 'text' in message_lower:
                color_cmd['targetShape'] = 'text'
                color_cmd['property'] = 'fill'  # Text uses fill
                response_text = f"Changed text color to {color}"
            elif 'all' in message_lower or 'everything' in message_lower:
                color_cmd['all'] = True
                response_text = f"Changed color of all objects to {color}"
            else:
                response_text = f"Changed {color_cmd['property']} color to {color}"
            
            commands.append(color_cmd)
    
    # Template customization commands - check these if no commands found yet
    if not commands:
        # Check for border/frame commands
        if ('border' in message_lower or 'frame' in message_lower) and any(word in message_lower for word in ['add', 'create', 'make', 'put']):
            border_color = '#000000'
            border_width = 3
            if 'frame' in message_lower:
                border_color = '#333333'
                border_width = 5
            commands.append({'type': 'add_border', 'color': border_color, 'width': border_width})
            response_text = "Added a decorative border to your design"
        
        # Check for text size changes - more flexible matching
        elif ('text' in message_lower or 'font' in message_lower) and any(word in message_lower for word in ['bigger', 'larger', 'increase', 'big', 'size up']):
            commands.append({'type': 'increase_text_size'})
            response_text = "Increased text size for better readability"
        
        elif ('text' in message_lower or 'font' in message_lower) and any(word in message_lower for word in ['smaller', 'reduce', 'decrease', 'small', 'size down']):
            commands.append({'type': 'decrease_text_size'})
            response_text = "Decreased text size"
        
        # Check for font changes
        elif 'font' in message_lower and any(word in message_lower for word in ['change', 'set', 'make', 'use']):
            font_match = re.search(r'(arial|helvetica|times|georgia|verdana|comic)', message_lower)
            if font_match:
                font_name = font_match.group(1).capitalize()
                if font_name == 'Times':
                    font_name = 'Times New Roman'
                elif font_name == 'Comic':
                    font_name = 'Comic Sans MS'
                commands.append({'type': 'change_font', 'font': font_name})
                response_text = f"Changed font to {font_name}"
        
        # Check for decoration commands
        elif ('decoration' in message_lower or 'decorative' in message_lower) and any(word in message_lower for word in ['add', 'create', 'make']):
            commands.append({'type': 'add_shape', 'shape': 'circle', 'color': '#ffd700', 'decorative': True})
            response_text = "Added decorative elements to your design"
        
        # Check for card/template background color
        elif any(word in message_lower for word in ['card', 'template', 'background']) and any(word in message_lower for word in ['color', 'change', 'set', 'make']):
            color_match = re.search(r'(?:#|color\s+)?([a-z]+|#[0-9a-fA-F]{6}|rgb\([^)]+\))', message, re.IGNORECASE)
            if color_match:
                color = color_match.group(1)
                color_map = {
                    'red': '#ff0000', 'blue': '#0000ff', 'green': '#008000',
                    'yellow': '#ffff00', 'white': '#ffffff', 'black': '#000000',
                    'orange': '#ffa500', 'purple': '#800080', 'pink': '#ffc0cb'
                }
                color = color_map.get(color.lower(), color if color.startswith('#') or color.startswith('rgb') else '#ffffff')
                commands.append({'type': 'change_background', 'color': color})
                response_text = f"Changed card/template background to {color}"
    
    # If no commands parsed, provide text responses
    if not commands:
        # Personalized greeting
        if any(word in message_lower for word in ['hi', 'hello', 'hey', 'help']):
            if profile_data:
                disability_type = profile_data.get('disability_type', '')
                response_text = f"Hello! I'm here to help you customize your template. I can change colors, add shapes, modify text, and more! Try: 'change background to blue', 'add a border', 'make text bigger', or 'add a circle'."
            else:
                response_text = "Hello! I'm your Neuropilot AI assistant. I can help you customize templates! Try: 'change background to blue', 'add a border', 'add rectangle', 'make text bigger', or 'change text color to red'."
        
        # Color-related questions
        elif any(word in message_lower for word in ['color', 'colour', 'palette', 'hue']):
            suggestions = []
            if profile_data and profile_data.get('preferences', {}).get('high_contrast'):
                suggestions.append("Since you prefer high contrast, try using complementary colors like blue and orange, or black and white for maximum visibility.")
            else:
                suggestions.append("For good color combinations, try complementary colors (opposites on color wheel) or analogous colors (next to each other).")
            suggestions.append("You can change colors by saying 'change color to blue' or 'set fill to #ff0000'.")
            response_text = " ".join(suggestions)
        
        # Layout questions
        elif any(word in message_lower for word in ['layout', 'arrange', 'organize', 'align', 'spacing']):
            suggestions = []
            if profile_data and profile_data.get('preferences', {}).get('simple_layouts'):
                suggestions.append("For simple layouts, use clear spacing between elements (at least 20-30px). Group related items together.")
            else:
                suggestions.append("Try using the alignment tools to organize your elements. Create visual hierarchy with size and spacing.")
            suggestions.append("Consider using a grid system for consistent spacing.")
            response_text = " ".join(suggestions)
        
        # Typography questions
        elif any(word in message_lower for word in ['text', 'font', 'typography', 'readable', 'readability']):
            suggestions = []
            if profile_data and profile_data.get('preferences', {}).get('large_fonts'):
                suggestions.append("Since you prefer larger fonts, use at least 16-18px for body text. Increase line height to 1.6-1.8 for better readability.")
            if profile_data and profile_data.get('preferences', {}).get('dyslexia_font'):
                suggestions.append("Consider using dyslexia-friendly fonts like OpenDyslexic, Comic Sans, or Arial with increased letter spacing.")
            else:
                suggestions.append("Use clear, sans-serif fonts like Arial or Helvetica. Ensure good contrast between text and background.")
            suggestions.append("Try 'add text: Hello' to add text to your canvas.")
            response_text = " ".join(suggestions)
        
        # Design improvement
        elif any(word in message_lower for word in ['improve', 'better', 'enhance', 'suggest']):
            suggestions = []
            if canvas_state.get('objects', 0) > 10:
                suggestions.append("Your design has many elements. Consider grouping related items or simplifying the layout.")
            if canvas_state.get('hasText') and not canvas_state.get('hasShapes'):
                suggestions.append("Try adding some shapes or visual elements to complement your text. Say 'add rectangle' to add a shape.")
            if not canvas_state.get('hasText') and canvas_state.get('hasShapes'):
                suggestions.append("Consider adding text labels or descriptions to your shapes for clarity. Say 'add text: Label' to add text.")
            if not suggestions:
                suggestions.append("Your design looks good! Consider checking color contrast and ensuring all elements are properly aligned.")
            response_text = " ".join(suggestions) if suggestions else "Your design is coming along well! Keep experimenting with different tools and layouts."
        
        # Tool suggestions
        elif any(word in message_lower for word in ['tool', 'how to', 'use', 'create']):
            if 'text' in message_lower:
                response_text = "To add text, click the Text tool (T icon) in the left toolbar, then click on the canvas where you want the text. Or just say 'add text: Hello' and I'll do it for you!"
            elif 'shape' in message_lower or 'rectangle' in message_lower or 'circle' in message_lower:
                response_text = "To add shapes, click the Rectangle, Circle, or Triangle tool in the left toolbar, then click on the canvas. Or say 'add rectangle' and I'll add it for you!"
            elif 'draw' in message_lower or 'pen' in message_lower:
                response_text = "To draw, click the Pen or Brush tool, then draw on the canvas. Or say 'switch to pen tool' and I'll activate it for you!"
            elif 'image' in message_lower:
                response_text = "To add images, click the Image tool, then select an image from your computer. It will be added to the canvas and you can resize it."
            else:
                response_text = "I can help you with text, shapes, drawing, images, and more. I can also execute commands! Try: 'add rectangle', 'change background to blue', 'delete selected', or 'clear canvas'."
        
        # General fallback
        else:
            response_text = f"I understand you're asking about: '{message}'. I can help with design suggestions and execute commands! Try: 'add rectangle', 'change background to blue', 'add text: Hello', 'delete selected', or 'clear canvas'."
    
    # Generate proactive suggestions based on canvas state
    suggestions = []
    if canvas_state.get('objects', 0) > 0:
        # If there are objects, suggest customization options
        if not canvas_state.get('hasShapes'):
            suggestions.append({'text': 'Add a decorative shape', 'command': {'type': 'add_shape', 'shape': 'circle', 'color': '#ffd700'}})
        if canvas_state.get('hasText'):
            suggestions.append({'text': 'Make text bigger', 'command': {'type': 'increase_text_size'}})
            suggestions.append({'text': 'Change text color', 'command': {'type': 'change_color', 'targetShape': 'text', 'property': 'fill', 'color': '#ff0000'}})
        suggestions.append({'text': 'Add a border', 'command': {'type': 'add_border', 'color': '#000000', 'width': 3}})
        suggestions.append({'text': 'Change background', 'command': {'type': 'change_background', 'color': '#f0f0f0'}})
    else:
        # If canvas is empty, suggest starting elements
        suggestions.append({'text': 'Add a rectangle', 'command': {'type': 'add_shape', 'shape': 'rectangle', 'color': '#3b82f6'}})
        suggestions.append({'text': 'Add text', 'command': {'type': 'add_text', 'text': 'Hello'}})
        suggestions.append({'text': 'Add a circle', 'command': {'type': 'add_shape', 'shape': 'circle', 'color': '#10b981'}})
    
    return {
        'response': response_text,
        'commands': commands,
        'suggestions': suggestions[:4]  # Limit to 4 suggestions
    }