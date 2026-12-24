"""Lapse: a timelapse workbench for LightCraft. Requirements live in spec/."""

import logging

from lapse import i18n
from lapse.core import text

__version__ = "0.1.0"

# nothing is logged anywhere until `lapse.diagnostics.start` adds the log files
logging.getLogger(__name__).addHandler(logging.NullHandler())

text.register(i18n.t)
