import re

SENSITIVE = re.compile(
    r"(?i)\b(?:bearer\s+|(?:token|password|api[_-]?key)\s*[:=]\s*)[^\s,;]+"
    r"|\b(?:sk-[\w-]{10,}|gh[opsu]_[\w]{10,}|AQ\.[A-Za-z0-9_-]{32,}|AIza[A-Za-z0-9_-]{35})"
    r"|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b"
    r"|\b(?:\d{1,3}\.){3}\d{1,3}(?=\b)"
    r"|(?<![\w:])(?:[a-f0-9]{0,4}:){2,}[a-f0-9:]{0,39}(?![\w:])"
)


def clean_text(value: str) -> str:
    return SENSITIVE.sub("[redacted]", value)


def clean_data(value: object) -> object:
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, list):
        return [clean_data(item) for item in value]
    if isinstance(value, dict):
        return {key: clean_data(item) for key, item in value.items()}
    return value
