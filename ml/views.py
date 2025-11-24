from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.contrib.auth.decorators import login_required
from design.models import CognitiveProfile
import json
import logging
from ml.services.prediction_engine import PredictionEngine

logger = logging.getLogger(__name__)

@csrf_exempt
@require_http_methods(["POST"])
def predict_hesitation(request):
    """API endpoint for hesitation prediction with cognitive profile integration"""
    try:
        data = json.loads(request.body)
        
        # Get user's cognitive profile if authenticated
        profile_data = None
        if request.user.is_authenticated:
            try:
                profile = CognitiveProfile.objects.get(user=request.user)
                profile_data = profile.to_ml_features()
            except CognitiveProfile.DoesNotExist:
                pass  # No profile - that's OK, will use defaults
        
        # Combine interaction data with profile data
        enhanced_data = {
            **data,
            'cognitive_profile': profile_data
        }
        
        prediction_engine = PredictionEngine.get_instance()
        result = prediction_engine.predict_hesitation(enhanced_data)
        
        # Always return success - system works with or without model
        return JsonResponse({
            'success': True,
            'prediction': result,
            'model_loaded': prediction_engine.is_loaded,
            'profile_used': profile_data is not None
        })
        
    except Exception as e:
        # Even on error, return a valid response with fallback suggestions
        logger.warning(f"Prediction API error, using fallback: {e}")
        return JsonResponse({
            'success': True,  # Still return success
            'prediction': {
                'hesitation': False,
                'confidence': 0.5,
                'suggested_commands': [],
                'personalized_suggestions': [],
                'model_available': False
            },
            'model_loaded': False,
            'profile_used': False
        })

@require_http_methods(["GET"])
def model_status(request):
    """Check model status"""
    prediction_engine = PredictionEngine.get_instance()
    
    return JsonResponse({
        'model_loaded': prediction_engine.is_loaded,
        'predictions_processed': len(prediction_engine.prediction_buffer)
    })
