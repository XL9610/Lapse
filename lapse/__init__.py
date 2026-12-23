"""Lapse: a timelapse workbench for LightCraft. Requirements live in spec/."""

from lapse import i18n
from lapse.core import text

__version__ = "0.1.0"

text.register(i18n.t)
