from django.db import models
from django.contrib.auth.models import User
import json


class Design(models.Model):
    """Store user design projects"""
    STATUS_CHOICES = [
        ('ongoing', 'Ongoing'),
        ('completed', 'Completed'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='designs')
    title = models.CharField(max_length=200)
    data = models.JSONField()  # the canvas data from Vue/Fabric.js
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='ongoing')
    productivity_report = models.JSONField(default=dict, blank=True, help_text="Productivity report data")
    session_start_time = models.DateTimeField(null=True, blank=True, help_text="When the design session started")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
    
    def __str__(self):
        return self.title


class CognitiveProfile(models.Model):
    """Store user's cognitive disability profile and preferences"""
    
    DISABILITY_CHOICES = [
        ('adhd', 'ADHD'),
        ('dyslexia', 'Dyslexia'),
        ('both', 'Both ADHD and Dyslexia'),
        ('other', 'Other Cognitive Disability'),
        ('none', 'No Disability (Testing/Research)'),
    ]
    
    SEVERITY_CHOICES = [
        ('mild', 'Mild'),
        ('moderate', 'Moderate'),
        ('severe', 'Severe'),
    ]
    
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='cognitive_profile')
    
    # Basic Profile
    disability_type = models.CharField(max_length=20, choices=DISABILITY_CHOICES)
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default='moderate')
    diagnosed = models.BooleanField(default=False, help_text="Professionally diagnosed?")
    
    # ADHD-Specific Challenges (JSON field for flexibility)
    adhd_challenges = models.JSONField(default=dict, blank=True, help_text="Stores ADHD-related challenges")
    # Options: focus_difficulty, impulsivity, hyperactivity, time_management, organization
    
    # Dyslexia-Specific Challenges
    dyslexia_challenges = models.JSONField(default=dict, blank=True, help_text="Stores dyslexia-related challenges")
    # Options: reading_difficulty, letter_confusion, word_spacing, line_tracking
    
    # Visual Preferences
    prefers_high_contrast = models.BooleanField(default=False)
    prefers_large_fonts = models.BooleanField(default=False)
    prefers_dyslexia_font = models.BooleanField(default=False)
    sensitive_to_animations = models.BooleanField(default=False)
    sensitive_to_bright_colors = models.BooleanField(default=False)
    
    # Interface Preferences
    prefers_simple_layouts = models.BooleanField(default=True)
    needs_frequent_breaks = models.BooleanField(default=False)
    prefers_step_by_step_guidance = models.BooleanField(default=True)
    prefers_voice_feedback = models.BooleanField(default=False)
    
    # Working Style
    typical_work_duration = models.IntegerField(default=30, help_text="Minutes before needing a break")
    best_time_of_day = models.CharField(max_length=20, default='morning', 
                                        choices=[('morning', 'Morning'), 
                                                ('afternoon', 'Afternoon'), 
                                                ('evening', 'Evening')])
    
    # Additional Notes
    additional_needs = models.TextField(blank=True, help_text="Any other specific needs or preferences")
    
    # Metadata
    completed_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'cognitive_profiles'
        verbose_name = 'Cognitive Profile'
        verbose_name_plural = 'Cognitive Profiles'
    
    def __str__(self):
        return f"{self.user.username}'s Cognitive Profile ({self.disability_type})"
    
    def get_adhd_challenges_list(self):
        """Return list of ADHD challenges"""
        return [k for k, v in self.adhd_challenges.items() if v]
    
    def get_dyslexia_challenges_list(self):
        """Return list of dyslexia challenges"""
        return [k for k, v in self.dyslexia_challenges.items() if v]
    
    def get_profile_vector(self):
        """
        Convert profile to a numerical vector for ML model input
        This will be used to personalize the AI suggestions
        """
        vector = {
            'disability_type': {
                'adhd': 1, 'dyslexia': 2, 'both': 3, 'other': 4, 'none': 0
            }.get(self.disability_type, 0),
            'severity': {
                'mild': 1, 'moderate': 2, 'severe': 3
            }.get(self.severity, 2),
            'focus_difficulty': int(self.adhd_challenges.get('focus_difficulty', False)),
            'reading_difficulty': int(self.dyslexia_challenges.get('reading_difficulty', False)),
            'high_contrast_pref': int(self.prefers_high_contrast),
            'large_font_pref': int(self.prefers_large_fonts),
            'simple_layout_pref': int(self.prefers_simple_layouts),
            'animation_sensitivity': int(self.sensitive_to_animations),
            'needs_guidance': int(self.prefers_step_by_step_guidance),
            'work_duration': self.typical_work_duration / 60.0,  # Normalize to hours
        }
        return vector
    
    def to_ml_features(self):
        """
        Format profile data for ML model consumption
        Returns a dictionary that can be used with the prediction engine
        """
        return {
            'user_profile': self.get_profile_vector(),
            'disability_type': self.disability_type,
            'severity': self.severity,
            'preferences': {
                'high_contrast': self.prefers_high_contrast,
                'large_fonts': self.prefers_large_fonts,
                'simple_layouts': self.prefers_simple_layouts,
                'dyslexia_font': self.prefers_dyslexia_font,
                'sensitive_animations': self.sensitive_to_animations,
                'sensitive_colors': self.sensitive_to_bright_colors,
            },
            'challenges': {
                'adhd': self.get_adhd_challenges_list(),
                'dyslexia': self.get_dyslexia_challenges_list(),
            }
        }


class DesignSession(models.Model):
    """Track user design sessions for ML training and analytics"""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='design_sessions')
    cognitive_profile = models.ForeignKey(CognitiveProfile, on_delete=models.SET_NULL, null=True, blank=True)
    design = models.ForeignKey(Design, on_delete=models.SET_NULL, null=True, blank=True, related_name='sessions')
    
    session_start = models.DateTimeField(auto_now_add=True)
    session_end = models.DateTimeField(null=True, blank=True)
    
    # Session Metrics
    total_actions = models.IntegerField(default=0)
    hesitation_count = models.IntegerField(default=0)
    tools_used = models.JSONField(default=list, help_text="List of tools used in this session")
    suggestions_shown = models.IntegerField(default=0)
    suggestions_accepted = models.IntegerField(default=0)
    
    # Interaction Data (for ML training)
    interaction_log = models.JSONField(default=list, help_text="Detailed log of user interactions")
    
    class Meta:
        db_table = 'design_sessions'
        ordering = ['-session_start']
        verbose_name = 'Design Session'
        verbose_name_plural = 'Design Sessions'
    
    def __str__(self):
        return f"Session {self.id} - {self.user.username} ({self.session_start.strftime('%Y-%m-%d %H:%M')})"
    
    def calculate_duration_minutes(self):
        """Calculate session duration in minutes"""
        if self.session_end:
            delta = self.session_end - self.session_start
            return round(delta.total_seconds() / 60, 2)
        return 0
    
    def get_acceptance_rate(self):
        """Calculate suggestion acceptance rate"""
        if self.suggestions_shown == 0:
            return 0
        return round((self.suggestions_accepted / self.suggestions_shown) * 100, 2)
    
    def add_interaction(self, interaction_type, data):
        """Add an interaction to the log"""
        from django.utils import timezone
        interaction = {
            'timestamp': timezone.now().isoformat(),
            'type': interaction_type,
            'data': data
        }
        self.interaction_log.append(interaction)
        self.total_actions += 1
        self.save()