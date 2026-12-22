"""Validate the upstream Pillow fix while PyPI has no fixed release.

A VCS snapshot is not an indexed PyPI version. Check the full hash pinned by
pip, required codecs and provenance, and keep scanning the stable baseline's
advisories. Fail on a new or withdrawn advisory or when a replacement ships.
Remove this temporary guard when repinning to a patched stable wheel.
"""
import json
from pathlib import Path
from urllib.request import urlopen

from PIL import __version__, features

FIX = 'f1d7ae17507a9131ee5f7599dd045a6ef4d40e08'
DIGEST = 'df52016021bf423b62e56a09d5feb303d3ff429c320df4b2dbe7dff6bff25e05'
PIN = f'Pillow @ https://codeload.github.com/python-pillow/Pillow/tar.gz/{FIX}#sha256={DIGEST}'
requirements = Path(__file__).resolve().parents[1] / 'requirements.txt'
if PIN not in requirements.read_text().splitlines() or __version__ != '13.1.0.dev0':
    raise SystemExit('Unexpected Pillow source/version: review the temporary security pin.')
for codec in ('jpg', 'zlib', 'webp', 'freetype2'):
    if not features.check(codec):
        raise SystemExit(f'Missing required Pillow feature: {codec}')
with urlopen('https://pypi.org/pypi/Pillow/13.0.0/json', timeout=30) as response:
    advisories = json.load(response)['vulnerabilities']
if len(advisories) != 1 or advisories[0]['id'] != 'GHSA-rr9w-vmjp-9cg9' or advisories[0]['fixed_in']:
    raise SystemExit('Pillow advisory set changed. Reassess the pin and move to a fixed release.')
print(f'Pillow {__version__}: upstream fix {FIX}, GHSA-rr9w-vmjp-9cg9; stable repin pending.')
