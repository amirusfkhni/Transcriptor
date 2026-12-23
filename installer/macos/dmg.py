# How the disk image looks when it is opened (dmgbuild settings; used by scripts/build-macos.sh).
import os.path

app = defines["app"]                                            # noqa: F821 (given by dmgbuild)
files = [app]
symlinks = {"Applications": "/Applications"}
icon = os.path.join(os.getcwd(), "assets", "icon.icns")
background = os.path.join(os.getcwd(), "assets", "dmg-background.png")   # @2x beside it, for Retina screens
format = "ULMO"
filesystem = "HFS+"
window_rect = ((200, 160), (640, 400))
default_view = "icon-view"
icon_size = 112
text_size = 13
icon_locations = {os.path.basename(app): (170, 190), "Applications": (470, 190)}
