"""Mark the alternate frozen build before any Studio module imports."""

import sys

sys._fpvs_studio_preview = True
