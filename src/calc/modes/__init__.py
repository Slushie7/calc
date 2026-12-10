"""The calculator's modes.

To add a mode: subclass Mode (see base.py) in a new subpackage and list the class in MODES. The
app then provides its "<name>" and "mode <name>" commands, help, settings, copying and error
handling automatically.
"""

from .base import Mode, Output
from .calc import CalcMode
from .convert import ConvertMode
from .fuses import FusesMode
from .time import TimeMode

MODES: tuple[type[Mode], ...] = (CalcMode, TimeMode, ConvertMode, FusesMode)  # the first one is where the app starts

__all__ = ['MODES', 'CalcMode', 'ConvertMode', 'FusesMode', 'Mode', 'Output', 'TimeMode']
