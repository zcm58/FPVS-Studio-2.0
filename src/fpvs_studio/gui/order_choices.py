"""Shared participant reuse language for Setup and special-condition drafts."""

from PySide6.QtWidgets import QComboBox


def populate_order_choices(
    combo: QComboBox, *, images: bool = False, trials: bool = False,
) -> None:
    combo.addItem("Randomized — new for each participant", "new")
    combo.addItem("Pseudorandom — same for every participant", "fixed")
    if images:
        combo.addItem("Sequential — filename or list order", "sequential")
    if trials:
        combo.addItem("Manual — choose trials with an oddball", "manual")
