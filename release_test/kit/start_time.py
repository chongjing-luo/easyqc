"""Writes the time at which EasyQC's window is drawn, then EasyQC quits."""
import time

window.repaint()  # noqa: F821 - given by EasyQC
app.processEvents()  # noqa: F821
with open(arguments[0], "w") as answer:  # noqa: F821
    answer.write(repr(time.time()))
