"""Gen1 farmer photos: binary in the Odoo database -> image files -> Garage."""
import sys
from datetime import datetime


def die(msg):
    """Setup error: exit code 2."""
    print(f"photos_to_garage: {msg}", file=sys.stderr)
    sys.exit(2)


def log(msg):
    print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)
