"""Translated texts of the photo map: the web page (map.js) and the map pane."""
import json

from PySide6.QtCore import QLocale, QObject


class PhotoMapPageTexts(QObject):
    pass


def web_texts():
    """Texts of the map page in the interface language; the page replaces %1 and %2 (map.js)."""
    return {
        'lang': QLocale().name().split('_')[0] or 'en',
        'title': PhotoMapPageTexts.tr("Photo map"),
        'map': PhotoMapPageTexts.tr("Map of photo results"),
        #: Map button: fit the map to all photo points.
        'fit': PhotoMapPageTexts.tr("Show all"),
        #: Map toggle: the map follows the selected hit.
        'follow': PhotoMapPageTexts.tr("Follows selection"),
        #: Map toggle: the hit list shows only photos in the visible map area.
        'crop': PhotoMapPageTexts.tr("Visible area only"),
        'menu': PhotoMapPageTexts.tr("Map menu"),
        'contact': PhotoMapPageTexts.tr("Enter contact for map tiles …"),
        #: Map button: move the map to the selected photo.
        'jump': PhotoMapPageTexts.tr("Jump there"),
        'outside': PhotoMapPageTexts.tr("Selected photo is outside"),
        'no_place': PhotoMapPageTexts.tr("Selected photo has no place"),
        #: %1 number of loaded photos.
        'loading': PhotoMapPageTexts.tr("Loading places · %1"),
        #: %1 number of loaded photos, %2 total.
        'loading_total': PhotoMapPageTexts.tr("Loading places · %1 of %2"),
        'empty': PhotoMapPageTexts.tr("No photos with a place for the current result filters"),
        #: %1 number of photos without place.
        'empty_without': PhotoMapPageTexts.tr("No photos with a place for the current result filters (%1 without place)"),
        'without_location': PhotoMapPageTexts.tr("Photos without place ›"),
        #: Marker title: %1 photo name.
        'place_guessed': PhotoMapPageTexts.tr("%1 · place guessed"),
        #: Marker title of a group: %1 number of photos.
        'group': PhotoMapPageTexts.tr("%1 photos"),
        #: Marker title of a group: %1 number of photos, %2 photos with a guessed place.
        'group_guessed': PhotoMapPageTexts.tr("%1 photos · %2 of them place guessed"),
    }


def without_location_text(count):
    """Button of the map page; the pane sends it with the state, so the count gets the right form."""
    return PhotoMapPageTexts.tr("%Ln photo(s) without place ›", "", count)


def web_script(texts):
    """``texts.js`` of the map page: the texts as a JSON object, safe inside a script element."""
    return ('window.photoMapTexts = ' + json.dumps(texts).replace('</', '<\\/') + ';').encode('utf-8')

