import json

from django import template

register = template.Library()

# Only published presentation assets have reviewed derivatives.
_RETOUCHED = {
    f'images/equipment/{stem}.jpg': stem for stem in (
        'genetic-analyzer-3500', 'lyophilisateur', 'maldi-biotyper', 'mermade-4',
        'miseq', 'sanger-3500', 'scandrop-2', 'thermocycleur',
    )
}


@register.simple_tag
def service_presentation(service):
    """Public equipment copy, independent of administrator-managed prices."""
    from core.registry import get_service_def
    definition = get_service_def(service.code) or {}
    presentation = dict(definition.get('presentation', {}))
    stem = _RETOUCHED.get(presentation.get('photo_static'))
    if stem:
        width, height = (1490, 1117) if stem == 'genetic-analyzer-3500' else (2048, 1536)
        presentation.update(photo_small=f'images/retouched/{stem}-960.webp',
                            photo_large=f'images/retouched/{stem}.webp',
                            width=width, height=height)
    return presentation


@register.filter
def get_item(dictionary, key):
    """Access a dictionary item by key in templates."""
    if dictionary is None:
        return None
    if not hasattr(dictionary, 'get'):
        return None
    return dictionary.get(key)


@register.filter
def as_json(value):
    """Serialize a dict/list to a valid JSON string for an HTML data-attribute.

    ``{{ value|safe }}`` would emit a Python repr (single quotes) that
    ``JSON.parse`` rejects. This emits proper JSON so the client-side cost
    calculator and conditional-logic engine can parse the attribute.
    """
    if value is None:
        return ''
    # Return an ordinary string so Django's normal contextual HTML escaping
    # remains active.  Marking JSON as safe lets quotes or ``</script>`` from
    # editable service configuration break out of attributes/script blocks.
    return json.dumps(value, ensure_ascii=False)


@register.filter
def multiply(value, arg):
    """Multiply the value by the argument."""
    try:
        return float(value) * float(arg)
    except (ValueError, TypeError):
        return 0


@register.filter
def percentage(value, total):
    """Calculate percentage of value / total."""
    try:
        return round(float(value) / float(total) * 100, 1)
    except (ValueError, TypeError, ZeroDivisionError):
        return 0


@register.filter
def filename(path):
    """Extract filename from a file path."""
    if not path:
        return ""
    # Handle both string paths and Path objects
    from pathlib import Path
    if isinstance(path, Path):
        return path.name
    # Handle string paths
    return path.split('/')[-1].split('\\')[-1]


# Normal strings retain Django's autoescaping, including administrator-authored copy.
from core.catalogue import catalogue_text, catalogue_items
register.filter('catalogue_text', catalogue_text)
register.filter('catalogue_items', catalogue_items)
