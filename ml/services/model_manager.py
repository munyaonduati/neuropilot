import torch
import json
import os
from pathlib import Path
from django.conf import settings
import logging

logger = logging.getLogger(__name__)


class ModelManager:
    model = None
    current_version = None

    @classmethod
    def load_model(cls, version='current'):
        """Load model into memory"""
        try:
            print(f"Attempting to load model version: {version}")

            if version == 'current':
                model_path = settings.BASE_DIR / 'trained_models/current_model.pth'

                # Resolve symlink if present
                if model_path.is_symlink():
                    actual_path = model_path.resolve()
                    version = actual_path.stem.replace('_model', '')
                    print(f"Resolved 'current' symlink to version: {version}")
            else:
                model_path = settings.BASE_DIR / f'trained_models/{version}_model.pth'

            print(f"Model path: {model_path}")
            print(f"Path exists: {model_path.exists()}")

            if not model_path.exists():
                logger.warning(f"Model file not found: {model_path}")
                return False

            from ml.ml_models.neuropilot_model import create_model

            cls.model = create_model(num_commands=20, input_size=4)
            print("Model architecture created")

            # Try to load the model file
            try:
                state_dict = torch.load(
                    model_path,
                    map_location=torch.device('cpu'),
                    weights_only=False
                )
                
                # Try to load the state dict into the model
                cls.model.load_state_dict(state_dict)
                cls.model.eval()
            except Exception as load_error:
                # If the file is corrupted or wrong format, fail silently
                # This is expected if model hasn't been trained yet
                logger.info(f"Model file cannot be loaded (this is OK if model not trained yet): {load_error}")
                return False

            cls.current_version = version

            print(f"✅ Model {version} loaded successfully!")
            logger.info(f"Model {version} loaded successfully")
            return True

        except Exception as e:
            # Fail silently - model may not exist yet, which is OK
            logger.info(f"Model not available (this is OK): {e}")
            return False

    @classmethod
    def save_model(cls, model, version):
        """Save trained model"""
        try:
            model_dir = settings.BASE_DIR / 'trained_models'
            model_dir.mkdir(exist_ok=True)

            model_path = model_dir / f'{version}_model.pth'
            torch.save(model.state_dict(), model_path)
            print(f"Model saved to: {model_path}")

            current_path = model_dir / 'current_model.pth'
            if current_path.exists() or current_path.is_symlink():
                current_path.unlink()

            try:
                os.symlink(f'{version}_model.pth', current_path)
                print(f"Created symlink: {current_path} -> {version}_model.pth")
            except (OSError, NotImplementedError):
                import shutil
                shutil.copyfile(model_path, current_path)
                print(f"Copied current model file instead of symlink (Windows fallback)")

            logger.info(f"Model saved as version {version}")
            return True

        except Exception as e:
            print(f"❌ Error saving model: {e}")
            logger.error(f"Error saving model: {e}")
            return False

    @classmethod
    def get_model(cls):
        """Get the currently loaded model"""
        return cls.model

    @classmethod
    def is_model_loaded(cls):
        """Check if a model is currently loaded"""
        return cls.model is not None

    # -----------------------------
    # 🧩 NEW METHOD
    # -----------------------------
    @classmethod
    def generate_suggestions(cls, input_data):
        """
        Run inference using the loaded model and generate user-friendly suggestions.

        Args:
            input_data (dict or list): User or design data, e.g. tool usage stats.

        Returns:
            dict: Model prediction and generated insights.
        """
        if not cls.is_model_loaded():
            return {"error": "Model not loaded"}

        try:
            # Convert input_data (list or dict) to tensor
            if isinstance(input_data, dict):
                input_values = list(input_data.values())
            else:
                input_values = input_data

            input_tensor = torch.tensor([input_values], dtype=torch.float32)

            with torch.no_grad():
                output = cls.model(input_tensor)
                predicted_class = torch.argmax(output, dim=1).item()

            # Translate predictions into meaningful text
            suggestions_map = {
                0: "Try simplifying your layout — too many elements reduce focus.",
                1: "Consider adjusting color balance for better visual harmony.",
                2: "Your tool usage suggests a repetitive pattern — automate it!",
                3: "Experiment with contrast to improve text readability.",
                4: "Add whitespace to improve clarity and reduce clutter.",
                5: "Use consistent typography for a more professional look.",
                6: "You might try rearranging layers for better composition.",
                7: "Consider using fewer filters — it may distract from the design.",
                8: "Try saving your current design as a preset for future projects.",
                9: "Your workflow efficiency looks great — keep it up!",
            }

            suggestion = suggestions_map.get(predicted_class, "No specific suggestion available.")

            return {
                "prediction": int(predicted_class),
                "suggestion": suggestion
            }

        except Exception as e:
            logger.error(f"Error generating suggestions: {e}")
            return {"error": str(e)}
