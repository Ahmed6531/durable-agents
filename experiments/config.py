"""Draft v1 experiment inputs; paths are relative to the config file."""
import math
from pathlib import Path

import yaml


S1_SLOW_MS = 20000


def s1_pacing(failure):
    value = failure.get('s1_slow_ms', S1_SLOW_MS)
    if type(value) is not int or value != S1_SLOW_MS:
        raise ValueError('failure.s1_slow_ms must be 20000; Kamel applies/confirms it, never the runner')
    return value


def positive(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


def load_config(path, **overrides):
    path = Path(path).resolve()
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid YAML: {exc}") from exc
    if not isinstance(config, dict):
        raise ValueError("configuration must be an object")
    config.update({k: v for k, v in overrides.items() if v is not None})
    if type(config.get("version")) is not int or config["version"] != 1 or config.get("scenario") not in ("S0", "S1", "S2", "S3") or config.get("setup") not in ("A", "B", "C"):
        raise ValueError("expected version 1, scenario S0–S3, setup A–C")
    if type(config.get("runs")) is not int or config["runs"] < 1 or type(config.get("seed")) is not int:
        raise ValueError("runs must be positive integer; seed must be integer")
    if config.get("model_mode") not in ("stub", "bedrock"):
        raise ValueError("invalid model_mode")
    regions = config.get("regions")
    if not isinstance(regions, dict) or any(not isinstance(regions.get(k), str) or not regions[k].strip() for k in ("A", "B")):
        raise ValueError("regions must identify A and B")
    if regions["A"] == regions["B"]:
        raise ValueError("A and B must identify distinct regions")
    if not isinstance(config.get("probe"), dict) or not isinstance(config.get("failure"), dict):
        raise ValueError("probe and failure objects required")
    for key in ("interval_seconds", "timeout_seconds", "duration_seconds"):
        positive(config["probe"].get(key), f"probe.{key}")
    for key, default in (("task_timeout_seconds", None), ("request_timeout_seconds", 2), ("poll_interval_seconds", 0.1)):
        config[key] = positive(config.get(key, default), key)
    for key in ('script_timeout_seconds', 'cleanup_timeout_seconds'):
        config[key] = positive(config.get(key, 660), key)
    config['s0_cache_seconds'] = positive(config.get('s0_cache_seconds', 6), 's0_cache_seconds')
    if 'evidence_timeout_seconds' in config:
        positive(config['evidence_timeout_seconds'], 'evidence_timeout_seconds')
    config['sample_interval_seconds'] = positive(config.get('sample_interval_seconds', 1), 'sample_interval_seconds')
    if config.get('expected_app_version') is not None and (not isinstance(config['expected_app_version'], str) or not config['expected_app_version'].strip()):
        raise ValueError('expected_app_version must be a nonempty string or null')
    failure = config["failure"]
    failure["s1_slow_ms"] = s1_pacing(failure)
    if 'minimum_running' in config and (type(config['minimum_running']) is not int or config['minimum_running'] < 1):
        raise ValueError('minimum_running must be a positive integer')
    if type(failure.get('slow_ms', 40000)) is not int or not 1 <= failure.get('slow_ms', 40000) <= 300000:
        raise ValueError('failure.slow_ms must be an integer from 1 to 300000')
    if type(failure.get('iteration', 2)) is not int or failure.get('iteration', 2) < 0:
        raise ValueError('failure.iteration must be a nonnegative integer')
    if failure.get("trigger") not in ("none", "after_seconds", "crash_point", "after_checkpoint"):
        raise ValueError("unsupported failure trigger")
    for key in ("after_seconds", "slow_seconds"):
        value = failure.get(key, 0)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"failure.{key} must be finite and nonnegative")
    if failure.get("crash_point") not in (None, "before_intent", "after_intent", "after_tool", "before_checkpoint"):
        raise ValueError("invalid crash_point")
    if failure["trigger"] == "crash_point" and failure.get("crash_point") is None:
        raise ValueError("crash_point trigger requires crash_point")
    if config["scenario"] == "S3" and failure["trigger"] != "none" and failure.get("slow_seconds", 0) <= 0:
        raise ValueError("S3 requires positive slow_seconds")
    for key in ("dataset", "output_dir"):
        if not isinstance(config.get(key), str) or not config[key]:
            raise ValueError(f"{key} path required")
        config[key] = str((path.parent / config[key]).resolve())
    from experiments.probe import health_url
    if 'regional_urls' in config:
        if not isinstance(config['regional_urls'], dict) or any(k not in ('A', 'B') for k in config['regional_urls']):
            raise ValueError('regional_urls must map A/B to their direct API origins')
        for value in config['regional_urls'].values():
            health_url(value)
    if not isinstance(config.get("service_url"), str) or not config["service_url"].strip():
        raise ValueError("service_url must be a nonempty HTTP(S) base URL")
    health_url(config["service_url"])
    config["service_url"] = config["service_url"].rstrip("/")
    if config["service_url"].endswith("/health"):
        raise ValueError("service_url must be an API base URL")
    return config
