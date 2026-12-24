"""German names of version 0.47.0 and earlier: the only place that still knows them.

Later versions write English names to settings, histories, caches, logs and the splash channel. Readers translate the old
names with these tables once; everything that is written uses the new names. The module loads nothing, because
``splash.py`` and the bootstrap need it before the interface.
"""

# Splash screen: a running bootstrap of 0.47.0 starts the splash screen before the update and passes its
# channel to the new ``main.py``. Then the splash screen understands only these names.
SPLASH_OPTION = '--startbild'
SPLASH_OFF_OPTION = '--ohne-startbild'
SPLASH_ENV_CHANNEL = 'SDS_STARTBILD_KANAL'
SPLASH_ENV_PID = 'SDS_STARTBILD_PID'
SPLASH_COMMANDS = {'step': 'schritt', 'alive': 'lebt', 'done': 'fertig', 'state': 'zustand', 'image': 'bild'}
SPLASH_STEPS = {'load': 'laden', 'settings': 'einstellungen', 'take_over': 'uebernehmen', 'window': 'fenster'}
# Start times next to the settings.
START_TIMES_FILE = 'startzeiten.json'
START_TIMES_STEPS = 'schritte'
# Folder of the thumbnail cache next to the downloaded copies; renamed on first use.
THUMBNAIL_FOLDER = 'Miniaturen'
# Display settings (``layout.ini``): whether the match area of the preview is open.
MATCH_EXPANDED_KEY = 'preview/fundstelle_expanded'
# Until 0.46.1 the key of a collapsed history group ended in the German heading.
HISTORY_GROUPS = {'today': 'Heute', 'week': 'Diese Woche', 'older': 'Älter'}


def new_name(table, value):
    """New name for an old one from a table ``{new: old}``; other values unchanged."""
    return next((new for new, old in table.items() if old == value), value)


def splash_line(line):
    """Line of the channel as version 0.47.0 understands it."""
    command, separator, rest = line.partition(' ')
    if command == 'step':
        rest = ' '.join(SPLASH_STEPS.get(word, word) for word in rest.split(' ', 1))
    return SPLASH_COMMANDS.get(command, command) + separator + rest


def splash_line_from_old(line):
    """Line of a channel of version 0.47.0 in the current names; current lines unchanged."""
    command, separator, rest = line.partition(' ')
    command = new_name(SPLASH_COMMANDS, command)
    if command == 'step':
        rest = ' '.join(new_name(SPLASH_STEPS, word) for word in rest.split(' ', 1))
    return command + separator + rest
