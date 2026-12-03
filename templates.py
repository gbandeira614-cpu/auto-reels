"""
Template system for Auto-Reels Pipeline.
Loads and manages visual templates (intro/outro, styles, effects).
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .config import get_config


# Default template configurations
DEFAULT_TEMPLATES = {
    "default": {
        "name": "default",
        "description": "Clean, minimal template for general content",
        "intro": {
            "enabled": True,
            "duration": 3.0,
            "animation": "fade",
            "background": "blur",
            "text_template": "{streamer}",
            "font": "Inter-Bold",
            "font_size": 80,
            "color": "#FFFFFF",
        },
        "outro": {
            "enabled": True,
            "duration": 2.0,
            "animation": "fade",
            "text": "Follow para mais!",
            "cta_text": "Inscreva-se 👇",
            "font": "Inter-Medium",
            "font_size": 60,
            "color": "#FFFFFF",
        },
        "subtitle": {
            "style": "karaoke",
            "font": "Inter-Bold",
            "size": 72,
            "color": "#FFFFFF",
            "outline": {"color": "#000000", "width": 3},
            "highlight_color": "#FFD700",
            "position": "bottom-center",
            "margin_bottom": 220,
            "max_lines": 2,
            "chars_per_line": 42,
            "animation_duration": 0.15,
            "shadow": True,
            "shadow_color": "#000000",
            "shadow_offset": [2, 2],
        },
        "effects": {
            "auto_zoom": {"enabled": True, "range": [1.0, 1.25], "speed": "medium"},
            "emojis": {"enabled": True, "animation": "pop", "duration": 2.0},
            "beat_sync": {"enabled": False},
        },
        "branding": {
            "watermark": {
                "enabled": True,
                "text": "@handle",
                "position": "top-right",
                "opacity": 0.4,
                "font_size": 36,
                "font": "Inter-Regular",
                "color": "#FFFFFF",
                "margin": 40,
            }
        },
        "color_scheme": {
            "primary": "#FF6B35",
            "secondary": "#F7931E",
            "background": "#1A1A2E",
            "text": "#FFFFFF",
            "accent": "#FFD700",
        },
    },
    "gaming": {
        "name": "gaming",
        "description": "High-energy template for gaming highlights",
        "intro": {
            "enabled": True,
            "duration": 2.5,
            "animation": "glitch",
            "background": "gameplay_blur",
            "text_template": "{streamer} | {game}",
            "font": "Rajdhani-Bold",
            "font_size": 90,
            "color": "#00FF88",
        },
        "outro": {
            "enabled": True,
            "duration": 2.0,
            "animation": "glitch",
            "text": "GG! 🎮",
            "cta_text": "Follow para mais gameplay",
            "font": "Rajdhani-Medium",
            "font_size": 55,
            "color": "#00FF88",
        },
        "subtitle": {
            "style": "karaoke",
            "font": "Rajdhani-Bold",
            "size": 78,
            "color": "#FFFFFF",
            "outline": {"color": "#000000", "width": 4},
            "highlight_color": "#00FF88",
            "position": "bottom-center",
            "margin_bottom": 240,
            "max_lines": 2,
            "chars_per_line": 38,
            "animation_duration": 0.1,
            "shadow": True,
            "shadow_color": "#000000",
            "shadow_offset": [3, 3],
        },
        "effects": {
            "auto_zoom": {"enabled": True, "range": [1.0, 1.4], "speed": "fast"},
            "emojis": {"enabled": True, "animation": "bounce", "duration": 1.5},
            "beat_sync": {"enabled": True, "sensitivity": 0.7},
            "hit_markers": {"enabled": True, "style": "crosshair"},
        },
        "branding": {
            "watermark": {
                "enabled": True,
                "text": "@gamer_handle",
                "position": "top-right",
                "opacity": 0.5,
                "font_size": 32,
                "font": "Rajdhani-Regular",
                "color": "#00FF88",
                "margin": 35,
            }
        },
        "color_scheme": {
            "primary": "#00FF88",
            "secondary": "#FF6B35",
            "background": "#0D0D0D",
            "text": "#FFFFFF",
            "accent": "#FFD700",
        },
    },
    "podcast": {
        "name": "podcast",
        "description": "Clean, readable template for podcast clips",
        "intro": {
            "enabled": True,
            "duration": 3.5,
            "animation": "fade",
            "background": "solid",
            "text_template": "{podcast_name} | Ep. {episode}",
            "font": "Merriweather-Bold",
            "font_size": 70,
            "color": "#F5F5DC",
        },
        "outro": {
            "enabled": True,
            "duration": 3.0,
            "animation": "fade",
            "text": "Ouça o episódio completo",
            "cta_text": "Link na bio 🎙️",
            "font": "Merriweather-Regular",
            "font_size": 55,
            "color": "#D4A574",
        },
        "subtitle": {
            "style": "karaoke",
            "font": "Merriweather-Bold",
            "size": 68,
            "color": "#F5F5DC",
            "outline": {"color": "#2C1810", "width": 3},
            "highlight_color": "#D4A574",
            "position": "bottom-center",
            "margin_bottom": 200,
            "max_lines": 3,
            "chars_per_line": 48,
            "animation_duration": 0.2,
            "shadow": True,
            "shadow_color": "#2C1810",
            "shadow_offset": [2, 2],
        },
        "effects": {
            "auto_zoom": {"enabled": True, "range": [1.0, 1.15], "speed": "slow"},
            "emojis": {"enabled": False},
            "beat_sync": {"enabled": False},
            "speaker_labels": {"enabled": True, "position": "left"},
        },
        "branding": {
            "watermark": {
                "enabled": True,
                "text": "@podcast_handle",
                "position": "bottom-left",
                "opacity": 0.3,
                "font_size": 28,
                "font": "Merriweather-Regular",
                "color": "#D4A574",
                "margin": 50,
            }
        },
        "color_scheme": {
            "primary": "#D4A574",
            "secondary": "#8B6914",
            "background": "#1A1612",
            "text": "#F5F5DC",
            "accent": "#FFD700",
        },
    },
    "reaction": {
        "name": "reaction",
        "description": "Expressive template for reaction videos",
        "intro": {
            "enabled": True,
            "duration": 2.0,
            "animation": "zoom",
            "background": "reaction_frame",
            "text_template": "REACTING TO: {title}",
            "font": "Bangers-Regular",
            "font_size": 85,
            "color": "#FF3366",
        },
        "outro": {
            "enabled": True,
            "duration": 2.5,
            "animation": "zoom",
            "text": "O que achou? Comenta! 👇",
            "cta_text": "Inscreva-se para mais reações",
            "font": "Bangers-Regular",
            "font_size": 50,
            "color": "#FF3366",
        },
        "subtitle": {
            "style": "word_highlight",
            "font": "Bangers-Regular",
            "size": 75,
            "color": "#FFFFFF",
            "outline": {"color": "#000000", "width": 4},
            "highlight_color": "#FF3366",
            "position": "bottom-center",
            "margin_bottom": 250,
            "max_lines": 2,
            "chars_per_line": 35,
            "animation_duration": 0.08,
            "shadow": True,
            "shadow_color": "#000000",
            "shadow_offset": [3, 3],
        },
        "effects": {
            "auto_zoom": {"enabled": True, "range": [1.0, 1.35], "speed": "medium"},
            "emojis": {"enabled": True, "animation": "pop", "duration": 2.5, "size": 100},
            "beat_sync": {"enabled": False},
            "face_cam_border": {"enabled": True, "color": "#FF3366", "width": 8},
        },
        "branding": {
            "watermark": {
                "enabled": True,
                "text": "@reactor",
                "position": "top-left",
                "opacity": 0.5,
                "font_size": 36,
                "font": "Bangers-Regular",
                "color": "#FF3366",
                "margin": 30,
            }
        },
        "color_scheme": {
            "primary": "#FF3366",
            "secondary": "#FFCC00",
            "background": "#0F0F0F",
            "text": "#FFFFFF",
            "accent": "#00FFFF",
        },
    },
}


def ensure_templates_exist(templates_dir: str = "./templates") -> None:
    """Create default template JSON files if they don't exist."""
    Path(templates_dir).mkdir(parents=True, exist_ok=True)

    for name, template in DEFAULT_TEMPLATES.items():
        path = Path(templates_dir) / f"{name}.json"
        if not path.exists():
            with open(path, "w", encoding="utf-8") as f:
                json.dump(template, f, indent=2, ensure_ascii=False)


def load_template(template_name: str, templates_dir: Optional[str] = None) -> Dict[str, Any]:
    """Load a template by name."""
    config = get_config()
    dir_path = templates_dir or config.paths.templates_dir

    # Try JSON first
    path = Path(dir_path) / f"{template_name}.json"
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    # Try YAML
    path = Path(dir_path) / f"{template_name}.yaml"
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)

    # Try default
    if template_name in DEFAULT_TEMPLATES:
        return DEFAULT_TEMPLATES[template_name]

    # Fallback to default
    return DEFAULT_TEMPLATES["default"]


def get_template_style(template: Dict[str, Any], template_config) -> Dict[str, Any]:
    """Extract style configuration for composer."""
    return {
        "intro": template.get("intro", {}),
        "outro": template.get("outro", {}),
        "subtitle": template.get("subtitle", {}),
        "effects": template.get("effects", {}),
        "branding": template.get("branding", {}),
        "color_scheme": template.get("color_scheme", {}),
    }


def list_templates(templates_dir: Optional[str] = None) -> List[str]:
    """List available template names."""
    config = get_config()
    dir_path = Path(templates_dir or config.paths.templates_dir)

    if not dir_path.exists():
        return list(DEFAULT_TEMPLATES.keys())

    templates = set(DEFAULT_TEMPLATES.keys())
    for f in dir_path.glob("*.json"):
        templates.add(f.stem)
    for f in dir_path.glob("*.yaml"):
        templates.add(f.stem)

    return sorted(templates)


def create_custom_template(
    name: str,
    base: str = "default",
    overrides: Optional[Dict[str, Any]] = None,
    templates_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a custom template based on an existing one."""
    config = get_config()
    dir_path = Path(templates_dir or config.paths.templates_dir)
    dir_path.mkdir(parents=True, exist_ok=True)

    base_template = load_template(base, templates_dir)

    # Deep merge overrides
    import copy
    template = copy.deepcopy(base_template)
    template["name"] = name

    if overrides:
        template = _deep_merge(template, overrides)

    # Save
    path = dir_path / f"{name}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(template, f, indent=2, ensure_ascii=False)

    return template


def _deep_merge(base: Dict, override: Dict) -> Dict:
    """Deep merge two dictionaries."""
    import copy
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


# Initialize templates on import
ensure_templates_exist()