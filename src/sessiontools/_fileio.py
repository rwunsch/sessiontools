"""os.open flags for code that runs on Windows too, with no import of
sessionplatform at load time (a hook's bare python3 -I loads sessiontools;
see _private). The same values as sessionplatform.fileio: NOFOLLOW and
NONBLOCK are 0 on Windows, which has neither (AttributeError there before
anything is written); BINARY is os.O_BINARY on Windows, where os.open is
text mode otherwise (0x0A written as 0x0D 0x0A)."""

from __future__ import annotations

import os

NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
NONBLOCK = getattr(os, "O_NONBLOCK", 0)
BINARY = getattr(os, "O_BINARY", 0)
