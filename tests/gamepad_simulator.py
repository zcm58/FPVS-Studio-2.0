"""A test-only Windows controller. No driver installation or system input injection."""

from fpvs_studio.runtime import gamepad, xinput


class SimulatedPad:
    """Expose both Windows aliases of one controller through their native API shapes."""

    def __init__(self, monkeypatch, directory):
        self.connected = True
        self.slot = 0
        self.mask = 0
        self.error = 0
        self.subtype = 1
        self.polls = 0
        self.joystick_reads = 0
        self.path = directory / "private" / "gamepad.json"
        monkeypatch.setattr(gamepad, "_path", lambda: self.path)
        monkeypatch.setattr(gamepad, "_api", lambda: self)
        monkeypatch.setattr(xinput, "_api", lambda: self)

    def XInputGetCapabilities(self, slot, flags, caps):
        if not self.connected or self.slot != slot:
            return 1167
        caps._obj.type = 1
        caps._obj.subtype = self.subtype
        caps._obj.pad.buttons = 0xF3FF
        return self.error

    def XInputGetState(self, slot, state):
        self.polls += 1
        if not self.connected or self.slot != slot:
            return 1167
        state._obj.pad.buttons = self.mask
        state._obj.pad.triggers[0] = 255
        state._obj.pad.axes[1] = 2047
        return self.error

    def joyGetNumDevs(self):
        return 1

    def joyGetDevCapsW(self, slot, caps, size):
        caps._obj.name = "Logitech Device " + "W" * 15
        caps._obj.buttons = 12
        return 0

    def joyGetPosEx(self, slot, info):
        self.joystick_reads += 1
        info._obj[8] = self.mask
        return 0 if self.connected else 167

    def assign(self):
        device, = gamepad.xinput_gamepads()
        binding = gamepad.GamepadMapping(slot=self.slot, device=device.identity, yes=1, no=2)
        navigation = gamepad.ContinueMapping(slot=self.slot, device=device.identity, button=3)
        gamepad.save_mapping(binding)
        gamepad.save_continue(navigation)
        return binding, navigation
