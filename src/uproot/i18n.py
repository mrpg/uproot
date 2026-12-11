# Copyright Max R. P. Grossmann, Holger Gerhardt, et al., 2025.
# SPDX-License-Identifier: LGPL-3.0-or-later

"""
Basic usage:
    import uproot.i18n as i18n

    # Load your project's translations
    i18n.load("/path/to/your/locales/")

    # Use in templates: {% translate %}Welcome{% endtranslate %}
    # Use in code: i18n.lookup("Welcome", "de") -> "Willkommen"
"""

import hashlib
import os
import re
from collections.abc import Callable
from typing import Annotated

import meteorjson
import strictyaml
from jinja2 import BaseLoader, Environment

ISO639 = Annotated[
    str,
    "ISO 639 language code (ISO 639-1 codes preferred, e.g., en, de, it, pt)",
]

LANGUAGES: set[ISO639] = set()
LOCALES_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "default", "locales"
)

MISSING: set[tuple[str, ISO639]] = set()
TERMS: dict[str, dict[ISO639, str]] = {}
JSON: dict[ISO639, str] = {}
VERSIONS: dict[ISO639, str] = {}
VERSION: int = 0


def normalize(s: str) -> str:
    """Collapse and trim the same whitespace as the JavaScript lookup."""
    # Python's whitespace class includes extra controls and does not include BOM.
    return re.sub(
        r"[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+",
        " ",
        s,
    ).strip(" ")


class TranslateLoader(BaseLoader):
    def __init__(self, base_loader: BaseLoader) -> None:
        self.base_loader = base_loader
        self.pattern = r"{%\s*translate\s*%}(.*?){%\s*endtranslate\s*%}"

    def get_source(
        self, environment: Environment, template: str
    ) -> tuple[str, str | None, Callable[[], bool] | None]:
        source, filename, uptodate = self.base_loader.get_source(environment, template)

        def replace_translate_block(mtch: re.Match[str]) -> str:
            content = normalize(mtch.group(1))

            return compile_translate_block(content)

        processed_source = re.sub(
            self.pattern, replace_translate_block, source, flags=re.DOTALL
        )
        return processed_source, filename, uptodate


def missing(s: str, target: ISO639) -> str:
    from uproot.deployment import LOGGER

    LOGGER.debug(f"Missing translation into {target} of: '{s}'")

    MISSING.add((s, target))

    return s


def lookup(s: str, target: ISO639) -> str:
    try:
        return TERMS[s][target]
    except KeyError:
        # Try fallback with whitespace normalized, as in uproot.js.
        try:
            return TERMS[normalize(s)][target]
        except KeyError:
            return missing(s, target)


def compile_translate_block(s: str) -> str:
    out = ""

    for i, lang in enumerate(LANGUAGES):
        translated = lookup(s, lang)
        el_ = "el" if i > 0 else ""

        out += (
            "{% "
            + el_
            + "if _uproot_internal.language == '"
            + lang
            + "' %}"
            + translated
        )

    return (
        out
        + "{% else %}Missing translation into {{ _uproot_internal.language }} of '"
        + s
        + "'{% endif %}"
    )


def json(target: ISO639) -> str:
    if target not in JSON:
        translations = {
            src: translations[target]
            for src, translations in TERMS.items()
            if target in translations
        }

        JSON[target] = meteorjson.dumps(
            translations, option=meteorjson.OPT_SORT_KEYS
        ).decode()

    return JSON[target]


def script(target: ISO639) -> str:
    return f"window.uproot = window.uproot || {{}};\nwindow.uproot.terms = {json(target)};\n"


def version(target: ISO639) -> str:
    if target not in VERSIONS:
        VERSIONS[target] = hashlib.sha256(script(target).encode()).hexdigest()[:16]

    return VERSIONS[target]


def load(yaml_path: str) -> None:
    """
    Load translation terms from YAML files or directory.

    Args:
        yaml_path: Path to directory containing YAML files, or path to a single YAML file
    """
    global VERSION

    all_translations = {}

    if os.path.isfile(yaml_path):
        # Single YAML file - assume it contains all languages
        try:
            with open(yaml_path, encoding="utf-8") as f:
                data = strictyaml.load(f.read()).data
                if isinstance(data, dict):
                    all_translations = data
        except (OSError, UnicodeError, strictyaml.YAMLValidationError):
            return
    else:
        # Directory containing separate YAML files
        if not os.path.isdir(yaml_path):
            return

        # Load all YAML files in the directory
        for filename in os.listdir(yaml_path):
            if filename.endswith((".yml", ".yaml")):
                lang = filename.split(".")[0]
                file_path = os.path.join(yaml_path, filename)

                with open(file_path, encoding="utf-8") as f:
                    lang_data = strictyaml.load(f.read()).data

                    if isinstance(lang_data, dict):
                        all_translations[lang] = lang_data

    # Add translations to TERMS cache
    if all_translations:
        all_keys: set[str] = set()

        for lang_data in all_translations.values():
            if isinstance(lang_data, dict):
                all_keys.update(lang_data.keys())

        for key in all_keys:
            if key not in TERMS:
                TERMS[key] = {}

            for lang, lang_data in all_translations.items():
                if isinstance(lang_data, dict) and key in lang_data:
                    TERMS[key][lang] = lang_data[key]

        LANGUAGES.update(all_translations.keys())
        JSON.clear()
        VERSIONS.clear()
        VERSION += 1


def load_defaults() -> None:
    if os.path.exists(LOCALES_DIR):
        load(LOCALES_DIR)


load_defaults()
