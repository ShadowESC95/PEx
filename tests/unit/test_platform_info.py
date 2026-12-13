from pex.core.platform_info import (
    hardware_profile,
    user_config_path,
)


def test_hardware_profile():
    profile = hardware_profile()

    assert profile["system"] in [
        "Linux", "Windows", "Darwin"
    ]

    assert profile["architecture"]
    assert profile["logical_cpus"] >= 1
    assert profile["python"]


def test_user_configuration_path():
    path = user_config_path()

    assert path.name == "config.toml"
    assert path.parent.name == "pie"
