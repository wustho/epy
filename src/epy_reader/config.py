import dataclasses
import json
import os
import sys
import tempfile
from typing import Mapping, Tuple, Union

import epy_reader.settings as settings
from epy_reader.models import AppData, Key


class Config(AppData):
    def __init__(self):
        setting_dict = dataclasses.asdict(settings.Settings())
        keymap_dict = dataclasses.asdict(settings.CfgDefaultKeymaps())
        keymap_builtin_dict = dataclasses.asdict(settings.CfgBuiltinKeymaps())

        if os.path.isfile(self.filepath):
            if os.name == "posix":
                os.chmod(self.filepath, 0o600)
            with open(self.filepath) as f:
                cfg_user = json.load(f)
            Config.validate_user_config(cfg_user, setting_dict, keymap_dict)
            setting_dict = Config.update_dict(setting_dict, cfg_user["Setting"])
            keymap_dict = Config.update_dict(keymap_dict, cfg_user["Keymap"])
        else:
            self.save({"Setting": setting_dict, "Keymap": keymap_dict})

        keymap_dict_tuple = {k: tuple(v) for k, v in keymap_dict.items()}
        keymap_updated = {
            k: tuple([Key(i) for i in v])
            for k, v in Config.update_keys_tuple(keymap_dict_tuple, keymap_builtin_dict).items()
        }

        if sys.platform == "win32":
            setting_dict["PageScrollAnimation"] = False

        self.setting = settings.Settings(**setting_dict)
        self.keymap = settings.Keymap(**keymap_updated)
        # to build help menu text
        self.keymap_user_dict = keymap_dict

    @property
    def filepath(self) -> str:
        return os.path.join(self.prefix, "configuration.json") if self.prefix else os.devnull

    def save(self, cfg_dict):
        if not self.prefix:
            with open(self.filepath, "w") as file:
                json.dump(cfg_dict, file, indent=2)
            return

        fd, tmp_path = tempfile.mkstemp(prefix=".configuration-", dir=self.prefix)
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(cfg_dict, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
            if os.name == "posix":
                os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self.filepath)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    @staticmethod
    def validate_user_config(cfg_user, settings, keymaps) -> None:
        if not isinstance(cfg_user, dict):
            raise ValueError("Configuration must be a JSON object.")
        if not isinstance(cfg_user.get("Setting"), dict):
            raise ValueError("Configuration field 'Setting' must be an object.")
        if not isinstance(cfg_user.get("Keymap"), dict):
            raise ValueError("Configuration field 'Keymap' must be an object.")

        for key, value in cfg_user["Setting"].items():
            if key not in settings:
                continue
            default = settings[key]
            if isinstance(default, bool):
                valid = type(value) is bool
            elif isinstance(default, list):
                valid = isinstance(value, list) and all(isinstance(item, str) for item in value)
            elif default is None:
                valid = value is None or isinstance(value, str)
            else:
                valid = type(value) is type(default)
            if not valid:
                raise ValueError(f"Invalid value for configuration setting '{key}'.")

        for key, value in cfg_user["Keymap"].items():
            if key in keymaps and not isinstance(value, str):
                raise ValueError(f"Invalid value for key mapping '{key}'.")

    @staticmethod
    def update_dict(
        old_dict: Mapping[str, Union[str, int, bool]],
        new_dict: Mapping[str, Union[str, int, bool]],
        place_new=False,
    ) -> Mapping[str, Union[str, int, bool]]:
        """Returns a copy of `old_dict` after updating it with `new_dict`"""

        result = {**old_dict}
        for k, _ in new_dict.items():
            if k in result:
                result[k] = new_dict[k]
            elif place_new:
                result[k] = new_dict[k]

        return result

    @staticmethod
    def update_keys_tuple(
        old_keys: Mapping[str, Tuple[str, ...]],
        new_keys: Mapping[str, Tuple[str, ...]],
        place_new: bool = False,
    ) -> Mapping[str, Tuple[str, ...]]:
        """Returns a copy of `old_keys` after updating it with `new_keys`
        by appending the tuple value and removes duplicate"""

        result = {**old_keys}
        for k, _ in new_keys.items():
            if k in result:
                result[k] = tuple(set(result[k] + new_keys[k]))
            elif place_new:
                result[k] = tuple(set(new_keys[k]))

        return result
