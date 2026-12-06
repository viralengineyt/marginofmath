import re


def closing_line(config, narration):
    if (narration or '').rstrip().endswith('?'):
        return config.get('takeaway_fallback', 'Compare the full total before the next trade-off.')
    for terms, line in config.get('share_lines', []):
        if re.search(r'\b(?:' + terms + r')\b', narration, re.IGNORECASE):
            return line
    return config['spoken_text']
