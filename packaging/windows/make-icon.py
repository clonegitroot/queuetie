"""Convert the shared queuetie icon to Windows shortcut and executable sizes."""
from pathlib import Path
import sys

from PIL import Image

source, target = map(Path, sys.argv[1:])
with Image.open(source) as image:
    image.save(target, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
