from pathlib import Path

import yaml


def test_example_config_matches_documented_format():
    config = yaml.safe_load((Path(__file__).resolve().parents[1] / "experiments/example.yaml").read_text())
    assert config["version"] == 1
    assert config["scenario"] in {"S0", "S1", "S2", "S3"}
    assert config["setup"] in {"A", "B", "C"}
    assert type(config["runs"]) is int and config["runs"] > 0
    assert type(config["seed"]) is int
    assert config["model_mode"] in {"stub", "bedrock"}
    assert config["dataset"] and config["output_dir"] and config["service_url"]
    assert set(config["regions"]) == {"A", "B"}
    assert all(value > 0 for value in config["probe"].values())
    assert set(config["probe"]) == {"interval_seconds", "timeout_seconds", "duration_seconds"}
    assert config["task_timeout_seconds"] > 0
    assert config["failure"]["trigger"] == "after_seconds"
    assert config["failure"]["after_seconds"] >= 0
