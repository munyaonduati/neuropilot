import torch
import numpy as np
import logging
from collections import deque
from django.conf import settings
from ml.services.model_manager import ModelManager

logger = logging.getLogger(__name__)

class PredictionEngine:
    _instance = None
    
    def __init__(self):
        self.model = None
        self.is_loaded = False
        self.prediction_buffer = deque(maxlen=15)
        print("PredictionEngine initialized - attempting to load model...")
        self._try_load_model()
        
    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            print("Creating new PredictionEngine instance...")
            cls._instance = PredictionEngine()
        else:
            print("Returning existing PredictionEngine instance")
        return cls._instance
    
    def _try_load_model(self):
        """Try to load model on initialization - fails silently if model unavailable"""
        try:
            self.is_loaded = ModelManager.load_model('current')
            if self.is_loaded:
                self.model = ModelManager.get_model()
                logger.info("Neuropilot model loaded successfully in PredictionEngine")
            else:
                # Model not available - this is OK, we'll use profile-based suggestions
                logger.info("ML model not available - using profile-based suggestions mode")
        except Exception as e:
            # Silently handle model loading errors - system works without model
            logger.info(f"ML model unavailable - using fallback mode: {e}")
            self.is_loaded = False
    
    def predict_hesitation(self, interaction_data):
        """Predict if user is hesitating with cognitive profile integration"""
        # Extract profile data for personalized suggestions
        profile_data = interaction_data.get('cognitive_profile')
        
        if not self.is_loaded:
            # Try once more to load model
            self._try_load_model()
            if not self.is_loaded:
                # Model not available - use profile-based fallback (this is normal)
                # Even without model, we can provide profile-based suggestions
                # Use simple heuristics for hesitation detection
                inactivity_time = interaction_data.get('inactivity_time', 0)
                is_hesitating = inactivity_time > 5.0  # 5 seconds of inactivity (matches frontend)
                
                if profile_data:
                    return {
                        'hesitation': is_hesitating, 
                        'confidence': 0.6 if is_hesitating else 0.4, 
                        'suggested_commands': [],
                        'personalized_suggestions': self._generate_personalized_suggestions(is_hesitating, profile_data),
                        'model_available': False
                    }
                # Generate suggestions even without profile
                suggestions = self._generate_personalized_suggestions(is_hesitating, None)
                return {
                    'hesitation': is_hesitating, 
                    'confidence': 0.5, 
                    'suggested_commands': [], 
                    'personalized_suggestions': suggestions,
                    'model_available': False
                }
        
        try:
            features = self._extract_features(interaction_data)
            
            with torch.no_grad():
                prediction = self.model(features)
            
            formatted = self._format_prediction(prediction, profile_data)
            formatted['model_available'] = True
            return formatted
            
        except Exception as e:
            logger.warning(f"Prediction error, using fallback: {e}")
            # Return profile-based suggestions even on error
            inactivity_time = interaction_data.get('inactivity_time', 0)
            is_hesitating = inactivity_time > 3.0
            
            if profile_data:
                return {
                    'hesitation': is_hesitating, 
                    'confidence': 0.6 if is_hesitating else 0.4, 
                    'suggested_commands': [],
                    'personalized_suggestions': self._generate_personalized_suggestions(is_hesitating, profile_data),
                    'model_available': False
                }
            return {
                'hesitation': is_hesitating, 
                'confidence': 0.5, 
                'suggested_commands': [], 
                'personalized_suggestions': [],
                'model_available': False
            }
    
    def _extract_features(self, data):
        """Extract features from interaction data and cognitive profile"""
        # Base interaction features
        features = {
            'time_since_last_action': data.get('inactivity_time', 0),
            'current_tool': data.get('tool_id', 0),
            'cursor_velocity': data.get('cursor_velocity', 0),
            'click_frequency': data.get('click_frequency', 0),
            'session_duration': data.get('session_duration', 0),
            'recent_commands': data.get('recent_commands', [])
        }
        
        # Incorporate cognitive profile data if available
        profile = data.get('cognitive_profile')
        if profile:
            profile_vector = profile.get('user_profile', {})
            
            # Adjust hesitation threshold based on profile
            # Users with focus difficulty may hesitate more, so adjust sensitivity
            if profile_vector.get('focus_difficulty', 0):
                # Increase sensitivity to inactivity for users with focus issues
                features['time_since_last_action'] *= 1.3
            
            # Store profile info for personalized recommendations
            features['profile'] = profile
        
        return self._vectorize(features)
    
    def _vectorize(self, features):
        """Convert features to tensor"""
        # Use only the numerical features for now
        vector = np.array([
            features['time_since_last_action'],
            features['cursor_velocity'], 
            features['click_frequency'],
            features['session_duration']
        ], dtype=np.float32)
        return torch.from_numpy(vector).unsqueeze(0)
    
    def _format_prediction(self, prediction, profile_data=None):
        """Format model output for the frontend with personalized recommendations"""
        try:
            if isinstance(prediction, dict):
                # Extract values from tensors
                hesitation_tensor = prediction.get('hesitation', torch.tensor([[0.0]]))
                confidence_tensor = prediction.get('confidence', torch.tensor([[0.0]]))
                commands_tensor = prediction.get('suggested_commands', torch.tensor([[0.0]]))
                
                hesitation = bool(hesitation_tensor[0][0].item() > 0.5)
                confidence = float(confidence_tensor[0][0].item())
                
                # Get top suggested commands
                suggested_commands = []
                if commands_tensor is not None and len(commands_tensor.shape) > 1:
                    top_commands = torch.topk(commands_tensor[0], min(3, commands_tensor.shape[1]))
                    suggested_commands = top_commands.indices.tolist()
                
                # Generate personalized recommendations based on cognitive profile
                personalized_suggestions = self._generate_personalized_suggestions(
                    hesitation, profile_data
                )
                
                result = {
                    'hesitation': hesitation,
                    'confidence': confidence,
                    'suggested_commands': suggested_commands,
                    'personalized_suggestions': personalized_suggestions
                }
                return result
            else:
                return {'hesitation': False, 'confidence': 0.0, 'suggested_commands': [], 'personalized_suggestions': []}
                
        except Exception as e:
            logger.warning(f"Error formatting prediction: {e}")
            return {'hesitation': False, 'confidence': 0.0, 'suggested_commands': [], 'personalized_suggestions': []}
    
    def _generate_personalized_suggestions(self, is_hesitating, profile_data):
        """Generate personalized design suggestions based on cognitive profile - practical and actionable"""
        suggestions = []
        preferences = profile_data.get('preferences', {}) if profile_data else {}
        challenges = profile_data.get('challenges', {}) if profile_data else {}
        disability_type = profile_data.get('disability_type', '') if profile_data else ''
        
        if is_hesitating:
            # ADHD-specific suggestions
            if disability_type in ['adhd', 'both']:
                adhd_challenges = challenges.get('adhd', [])
                
                if 'focus_difficulty' in adhd_challenges:
                    suggestions.append({
                        'type': 'focus',
                        'title': 'Group Elements',
                        'message': 'Group selected elements together to reduce visual clutter. Select multiple objects and click Apply.',
                        'priority': 'high'
                    })
                
                if 'organization' in adhd_challenges:
                    suggestions.append({
                        'type': 'organization',
                        'title': 'Align Objects',
                        'message': 'Automatically align all objects in a grid layout for better organization.',
                        'priority': 'medium'
                    })
                
                if 'time_management' in adhd_challenges:
                    suggestions.append({
                        'type': 'break',
                        'title': 'Take a Break',
                        'message': 'You\'ve been working for a while. Consider taking a short break to maintain focus.',
                        'priority': 'medium'
                    })
            
            # Dyslexia-specific suggestions
            if disability_type in ['dyslexia', 'both']:
                dyslexia_challenges = challenges.get('dyslexia', [])
                
                if 'reading_difficulty' in dyslexia_challenges:
                    suggestions.append({
                        'type': 'readability',
                        'title': 'Improve Text Readability',
                        'message': 'Increase font size and improve contrast for all text on your canvas.',
                        'priority': 'high'
                    })
                
                if 'letter_confusion' in dyslexia_challenges:
                    suggestions.append({
                        'type': 'typography',
                        'title': 'Optimize Typography',
                        'message': 'Apply dyslexia-friendly fonts with increased letter spacing to all text.',
                        'priority': 'medium'
                    })
            
            # Preference-based suggestions
            if preferences.get('high_contrast'):
                suggestions.append({
                    'type': 'contrast',
                    'title': 'Improve Contrast',
                    'message': 'Enhance contrast for all objects on your canvas for better visibility.',
                    'priority': 'medium'
                })
            
            if preferences.get('simple_layouts'):
                suggestions.append({
                    'type': 'layout',
                    'title': 'Simplify Layout',
                    'message': 'Automatically arrange objects with better spacing to simplify your layout.',
                    'priority': 'low'
                })
        
        # Always provide practical, actionable suggestions when hesitating
        if is_hesitating:
            # Add general actionable suggestions that work for everyone
            # These are always available and directly actionable
            
            # Shape suggestions - always useful
            if len(suggestions) < 3:  # Don't overwhelm, limit suggestions
                suggestions.append({
                    'type': 'add_shape',
                    'title': 'Add Rectangle',
                    'message': 'Click Apply to add a blue rectangle to your canvas.',
                    'priority': 'high',
                    'shape': 'rectangle',
                    'color': '#3b82f6'
                })
            
            if len(suggestions) < 3:
                suggestions.append({
                    'type': 'add_shape',
                    'title': 'Add Circle',
                    'message': 'Click Apply to add a green circle to your canvas.',
                    'priority': 'high',
                    'shape': 'circle',
                    'color': '#10b981'
                })
            
            # Background color suggestion
            if len(suggestions) < 4:
                suggestions.append({
                    'type': 'change_background',
                    'title': 'Change Background',
                    'message': 'Click Apply to change canvas background to light gray.',
                    'priority': 'medium',
                    'color': '#f3f4f6'
                })
            
            # Text suggestion
            if len(suggestions) < 4:
                suggestions.append({
                    'type': 'add_text',
                    'title': 'Add Text',
                    'message': 'Click Apply to add a text box to your canvas.',
                    'priority': 'high',
                    'text': 'New Text'
                })
        
        # Always provide at least one practical suggestion if hesitating
        if is_hesitating and len(suggestions) == 0:
            suggestions.append({
                'type': 'organization',
                'title': 'Align Objects',
                'message': 'Automatically align all objects in a grid layout for better organization.',
                'priority': 'medium'
            })
        
        return suggestions
