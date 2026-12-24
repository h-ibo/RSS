"""dmgbuild settings: a window with the app and a link to Applications."""

application = "dist/Haber Özetleyici.app"
files = [application]
symlinks = {"Applications": "/Applications"}
icon_locations = {"Haber Özetleyici.app": (150, 170), "Applications": (390, 170)}
window_rect = ((200, 200), (540, 360))
icon_size = 110
format = "UDZO"
