import re


def closing_line(config, narration):
    for terms, line in config.get('share_lines', []):
        if re.search(r'\b(?:' + terms + r')\b', narration, re.IGNORECASE):
            return line
    return config['spoken_text']
