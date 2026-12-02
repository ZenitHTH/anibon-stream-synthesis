"""Zero-dependency JSON configuration loader and management for anibon-timestamper-local."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from common.log import log_warn
from common.resources import plugin_root

# Locate skill-level default config.json (skills/anibon-timestamper-local/config.json)
SKILL_ROOT = plugin_root() / "skills" / "anibon-timestamper-local"
SKILL_CONFIG_PATH = SKILL_ROOT / "config.json"
SKILL_DOTENV_PATH = SKILL_ROOT / ".env"

_CONFIG: Dict[str, Any] = {}


def _get_val(key: str, default: Any = None) -> Any:
    """Retrieve configuration value prioritizing os.environ over _CONFIG dictionary."""
    env_key = f"ANIBON_{key.upper()}"
    if env_key in os.environ and os.environ[env_key] != "":
        return os.environ[env_key]
    if key in os.environ and os.environ[key] != "":
        return os.environ[key]

    if key in _CONFIG:
        return _CONFIG[key]
    if key.lower() in _CONFIG:
        return _CONFIG[key.lower()]
    if env_key in _CONFIG:
        return _CONFIG[env_key]

    return default


def cfg_str(key: str, default: str) -> str:
    """Retrieve string configuration value or return default."""
    val = _get_val(key, default)
    if val is None or val == "":
        return default
    return str(val)


def cfg_int(key: str, default: int) -> int:
    """Retrieve integer configuration value or return default on error/empty."""
    val = _get_val(key, default)
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def cfg_float(key: str, default: float) -> float:
    """Retrieve float configuration value or return default on error/empty."""
    val = _get_val(key, default)
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def cfg_bool(key: str, default: bool) -> bool:
    """Retrieve boolean configuration value or return default on error/empty."""
    val = _get_val(key, default)
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    s = str(val).strip().lower()
    if s in ("1", "true", "t", "yes", "y", "on"):
        return True
    if s in ("0", "false", "f", "no", "n", "off"):
        return False
    return default


# Aliases for backward compatibility
env_str = cfg_str
env_int = cfg_int
env_float = cfg_float
env_bool = cfg_bool


def load_config(path: Optional[Path] = None, override: bool = False) -> Dict[str, Any]:
    """Load config.json file into in-memory _CONFIG dictionary.

    If path is omitted, loads SKILL_CONFIG_PATH if it exists.
    If override is True, replaces existing keys in _CONFIG and reloads constants.
    """
    global _CONFIG
    cfg_path = Path(path) if path else SKILL_CONFIG_PATH
    if not cfg_path or not cfg_path.is_file():
        return {}

    try:
        content = cfg_path.read_text(encoding="utf-8")
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            log_warn("config", f"{cfg_path} root is not a JSON object")
            return {}

        if override:
            _CONFIG = parsed.copy()
            reload_config()
        else:
            for k, v in parsed.items():
                if k not in _CONFIG:
                    _CONFIG[k] = v
            reload_config()

        return parsed
    except Exception as e:
        log_warn("config", f"failed to read {cfg_path}: {e}")
        return {}


def load_dotenv(path: Optional[Path] = None, override: bool = False) -> Dict[str, Any]:
    """Backward-compatible loader supporting both config.json and legacy .env files."""
    env_path = Path(path) if path else SKILL_CONFIG_PATH
    if not env_path or not env_path.is_file():
        env_path = SKILL_DOTENV_PATH
        if not env_path or not env_path.is_file():
            return {}

    if env_path.suffix.lower() == ".json":
        return load_config(env_path, override=override)

    try:
        content = env_path.read_text(encoding="utf-8")
        data: Dict[str, str] = {}
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            k, raw_val = line.split("=", 1)
            k = k.strip()
            v = raw_val.strip()
            if v.startswith('"'):
                m = re.match(r'^"([^"]*)"', v)
                if m:
                    v = m.group(1)
            elif v.startswith("'"):
                m = re.match(r"^'([^']*)'", v)
                if m:
                    v = m.group(1)
            elif " #" in v:
                v = v.split(" #", 1)[0].strip()
            data[k] = v
            if override or k not in os.environ:
                os.environ[k] = v

        if override:
            reload_config()
        return data
    except Exception as e:
        log_warn("config", f"failed to parse legacy .env {env_path}: {e}")
        return {}


# ── Configuration Constants ──────────────────────────────────────────────────
PRIMARY_HOST: str = "100.115.25.30"
DEFAULT_PORT: int = 1234
DEFAULT_CHAT_PATH: str = "/v1/chat/completions"
DEFAULT_MODEL: str = "gemma-4-12b-it-qat@q4_k_xl"
PROBE_TIMEOUT_SEC: float = 1.0

CHUNK_MAX_TOKENS: int = 4096
CHUNK_TIMEOUT_SEC: int = 180
MULTIMODAL_TIMEOUT_SEC: int = 180

PRUNE_MAX_TOKENS: int = 8192
PRUNE_TIMEOUT_SEC: int = 600

SUMMARIZER_MAX_TOKENS: int = 8192
SUMMARIZER_TIMEOUT_SEC: int = 600

ENTITY_CONTEXT_MAX_TOKENS: int = 300

DEFAULT_TEMPERATURE: float = 0.1
VISION_TEMPERATURE: float = 0.2
MAX_RETRIES: int = 2

PRUNE_MIN_INPUT: int = 60
PRUNE_TARGET_MIN: int = 40
PRUNE_TARGET_MAX: int = 60

DEDUP_MIN_GAP_SEC: int = 120
DEDUP_MAX_GAP_SEC: int = 300
STAMP_COLLISION_SEC: int = 45

DEFAULT_GROUP_SIZE: int = 4
DEFAULT_BLOCK_SIZE: int = 2400
BYTE_CAP_LIMIT: int = 3500
LINE_CAP_LIMIT: int = 25
LINE_WARN_LIMIT: int = 20

DEFAULT_MULTIMODAL_CHUNKS: bool = True
EVAL_BATCH_SIZE: int = 49152
TOKENS_PER_IMAGE: int = 260
SCENE_DELTA_THRESHOLD: float = 0.12
MAX_CHUNK_FRAMES: int = 24
STORYBOARD_TILE_WIDTH: int = 960
STORYBOARD_TILE_HEIGHT: int = 540
PASS1_WEBCAM_FRAMES: int = 9
COMPACT_CHUNK_MAX_LINES: int = 0
LIVECHAT_MAX_LINES: int = 0
WI_SNIPPET_LIMIT: int = 0
ENTITY_MAX_COUNT: int = 60

REACTION_MIN_GAP_SEC: int = 45
ONSET_SNAP_PRE_SEC: int = 20
ONSET_SNAP_POST_SEC: int = 35
FACE_MOTION_THRESHOLD: float = 0.060
FACE_SPIKE_RATIO: float = 2.2
FACE_POSE_THRESHOLD: float = 0.075
FACE_MAX_FRAMES: int = 9
REACTION_STORYBOARD_FRAMES: int = 4
WEBCAM_CORNER: str = "auto"
AUDIO_RMS_Z_THRESHOLD: float = 2.5
REACTION_VERIFY: bool = False


def _reload_reaction_config() -> None:
    """Reload reaction onset and webcam grounding configuration constants."""
    global REACTION_MIN_GAP_SEC, ONSET_SNAP_PRE_SEC, ONSET_SNAP_POST_SEC
    global FACE_MOTION_THRESHOLD, FACE_SPIKE_RATIO, FACE_POSE_THRESHOLD
    global FACE_MAX_FRAMES, REACTION_STORYBOARD_FRAMES, PASS1_WEBCAM_FRAMES, WEBCAM_CORNER, AUDIO_RMS_Z_THRESHOLD, REACTION_VERIFY

    REACTION_MIN_GAP_SEC = cfg_int("reaction_min_gap_sec", 45)
    ONSET_SNAP_PRE_SEC = cfg_int("onset_snap_pre_sec", 20)
    ONSET_SNAP_POST_SEC = cfg_int("onset_snap_post_sec", 35)
    FACE_MOTION_THRESHOLD = cfg_float("face_motion_threshold", 0.060)
    FACE_SPIKE_RATIO = cfg_float("face_spike_ratio", 2.2)
    FACE_POSE_THRESHOLD = cfg_float("face_pose_threshold", 0.075)
    FACE_MAX_FRAMES = cfg_int("face_max_frames", 9)
    REACTION_STORYBOARD_FRAMES = cfg_int("reaction_storyboard_frames", 4)
    PASS1_WEBCAM_FRAMES = cfg_int("pass1_webcam_frames", 6)
    WEBCAM_CORNER = cfg_str("webcam_corner", "auto")
    AUDIO_RMS_Z_THRESHOLD = cfg_float("audio_rms_z_threshold", 2.5)
    REACTION_VERIFY = cfg_bool("reaction_verify", False)


def reload_config() -> None:
    """Reload all module constants from active _CONFIG and os.environ."""
    global PRIMARY_HOST, DEFAULT_PORT, DEFAULT_CHAT_PATH, DEFAULT_MODEL, PROBE_TIMEOUT_SEC
    global CHUNK_MAX_TOKENS, CHUNK_TIMEOUT_SEC, MULTIMODAL_TIMEOUT_SEC
    global PRUNE_MAX_TOKENS, PRUNE_TIMEOUT_SEC, SUMMARIZER_MAX_TOKENS, SUMMARIZER_TIMEOUT_SEC
    global ENTITY_CONTEXT_MAX_TOKENS, DEFAULT_TEMPERATURE, VISION_TEMPERATURE, MAX_RETRIES
    global PRUNE_MIN_INPUT, PRUNE_TARGET_MIN, PRUNE_TARGET_MAX
    global DEDUP_MIN_GAP_SEC, DEDUP_MAX_GAP_SEC, STAMP_COLLISION_SEC
    global DEFAULT_GROUP_SIZE, DEFAULT_BLOCK_SIZE, BYTE_CAP_LIMIT, LINE_CAP_LIMIT, LINE_WARN_LIMIT
    global DEFAULT_MULTIMODAL_CHUNKS, EVAL_BATCH_SIZE, TOKENS_PER_IMAGE, SCENE_DELTA_THRESHOLD, MAX_CHUNK_FRAMES, COMPACT_CHUNK_MAX_LINES
    global LIVECHAT_MAX_LINES, WI_SNIPPET_LIMIT, ENTITY_MAX_COUNT
    global STORYBOARD_TILE_WIDTH, STORYBOARD_TILE_HEIGHT

    PRIMARY_HOST = cfg_str("primary_host", "100.115.25.30")
    DEFAULT_PORT = cfg_int("port", 1234)
    DEFAULT_CHAT_PATH = cfg_str("chat_path", "/v1/chat/completions")
    DEFAULT_MODEL = cfg_str("default_model", "gemma-4-12b-it-qat@q4_k_xl")
    PROBE_TIMEOUT_SEC = cfg_float("probe_timeout_sec", 1.0)

    CHUNK_MAX_TOKENS = cfg_int("chunk_max_tokens", 4096)
    CHUNK_TIMEOUT_SEC = cfg_int("chunk_timeout_sec", 180)
    MULTIMODAL_TIMEOUT_SEC = cfg_int("multimodal_timeout_sec", 180)

    PRUNE_MAX_TOKENS = cfg_int("prune_max_tokens", 8192)
    PRUNE_TIMEOUT_SEC = cfg_int("prune_timeout_sec", 600)

    SUMMARIZER_MAX_TOKENS = cfg_int("summarizer_max_tokens", 8192)
    SUMMARIZER_TIMEOUT_SEC = cfg_int("summarizer_timeout_sec", 600)

    ENTITY_CONTEXT_MAX_TOKENS = cfg_int("entity_context_max_tokens", 2000)

    DEFAULT_TEMPERATURE = cfg_float("temperature", 0.1)
    VISION_TEMPERATURE = cfg_float("vision_temperature", 0.2)
    MAX_RETRIES = cfg_int("max_retries", 2)

    PRUNE_MIN_INPUT = cfg_int("prune_min_input", 60)
    PRUNE_TARGET_MIN = cfg_int("prune_target_min", 40)
    PRUNE_TARGET_MAX = cfg_int("prune_target_max", 60)

    DEDUP_MIN_GAP_SEC = cfg_int("dedup_min_gap_sec", 120)
    DEDUP_MAX_GAP_SEC = cfg_int("dedup_max_gap_sec", 300)
    STAMP_COLLISION_SEC = cfg_int("stamp_collision_sec", 45)

    DEFAULT_GROUP_SIZE = cfg_int("group_size", 4)
    DEFAULT_BLOCK_SIZE = cfg_int("block_size", 2400)
    BYTE_CAP_LIMIT = cfg_int("byte_cap_limit", 3500)
    LINE_CAP_LIMIT = cfg_int("line_cap_limit", 25)
    LINE_WARN_LIMIT = cfg_int("line_warn_limit", 20)

    DEFAULT_MULTIMODAL_CHUNKS = cfg_bool("multimodal_chunks", True)
    EVAL_BATCH_SIZE = cfg_int("eval_batch_size", 49152)
    TOKENS_PER_IMAGE = cfg_int("tokens_per_image", 260)
    SCENE_DELTA_THRESHOLD = cfg_float("scene_delta_threshold", 0.12)
    MAX_CHUNK_FRAMES = cfg_int("max_chunk_frames", 24)
    STORYBOARD_TILE_WIDTH = cfg_int("storyboard_tile_width", 960)
    STORYBOARD_TILE_HEIGHT = cfg_int("storyboard_tile_height", 540)
    COMPACT_CHUNK_MAX_LINES = cfg_int("compact_chunk_max_lines", 0)
    LIVECHAT_MAX_LINES = cfg_int("livechat_max_lines", 0)
    WI_SNIPPET_LIMIT = cfg_int("wi_snippet_limit", 0)
    ENTITY_MAX_COUNT = cfg_int("entity_max_count", 60)
    _reload_reaction_config()


# Initialize from default config.json
load_config(SKILL_CONFIG_PATH, override=False)

