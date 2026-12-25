"""Immutable NAS requests, independent of metadata-only result filters."""

import re
from dataclasses import asdict, dataclass

from PySide6.QtCore import QObject

from .filters import Filters
from ..errors import ConfigurationError


class NasQueryTexts(QObject):
    pass


def freeze(item):
    """Hashable form of a condition; OR groups keep their member order."""
    pairs = item.items() if isinstance(item, dict) else (tuple(p) for p in item)
    return tuple(
        sorted(
            (key, tuple(tuple(sorted(dict(m).items())) for m in value))
            if key == "group"
            else (key, value)
            for key, value in pairs
        )
    )


def thaw(frozen):
    """Plain dict of a frozen condition; group members become dicts again."""
    condition = dict(frozen)
    if "group" in condition:
        condition["group"] = [dict(member) for member in condition["group"]]
    return condition


@dataclass(frozen=True)
class NasQuery:
    text: str = ""
    mode: str = "all"
    syntax: str = "simple"
    content_all: str = ""
    content_any: str = ""
    content_none: str = ""
    content_phrase: str = ""
    kind: str = "all"
    extensions: str = ""
    min_kb: int = 0
    max_kb: int = 0
    date_from: str = ""
    date_to: str = ""
    extra_criteria: tuple = ()
    expand: bool = False
    exact_terms: tuple = ()
    where: str = "everywhere"
    labels: tuple = ()
    label_match: str = "any"
    photos: bool = False
    photo_tag: str = ""
    photo_place: str = ""
    photo_person: str = ""
    photo_concept: str = ""
    photo_album: str = ""
    photo_rating: int = 0
    photo_favorite: bool = False
    # The checked terms per typed word; the word is searched
    # as OR of all checked terms. Empty = as typed.
    word_terms: tuple = ()
    legacy_text: str | None = None

    def __post_init__(self):
        # Freeze nested conditions too: editing a draft must not mutate an active request.
        self._set(extra_criteria=tuple(freeze(item) for item in self.extra_criteria),
                  exact_terms=tuple(self.exact_terms), labels=tuple(self.labels))
        self._check_scope()
        self._check_values()
        self._drop_edited_legacy_text()
        if self.exact_terms:
            self._quote_exact_terms()
        self._normalize_word_terms()
        self.adapter().criteria()
        # Simple drafts are shown while incomplete. The request boundary compiles them.
        if self.syntax == 'boolean':
            self.keyword(self.legacy_text if self.legacy_text is not None else self.text)

    def _set(self, **values):
        for name, value in values.items():
            object.__setattr__(self, name, value)

    def _check_scope(self):
        if self.label_match not in {"any", "all"}:
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid label combination."))
        if self.where not in {"everywhere", "ordinary", "shared", "folder", "mydrive"} or len(self.labels) > 100 or any(not isinstance(v, str) or not v or len(v) > 512 for v in self.labels):
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid search area or label filter."))

    def _check_values(self):
        if (
            not isinstance(self.text, str)
            or len(self.text) > 1024
            or self.mode not in {"all", "name", "content"}
            or any(type(value) is not bool for value in (self.expand, self.photos, self.photo_favorite))
            or type(self.photo_rating) is not int or not 0 <= self.photo_rating <= 5
            or any(not isinstance(value, str) or len(value) > 512
                   for value in (self.photo_tag, self.photo_place, self.photo_person, self.photo_concept, self.photo_album))
        ):
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid NAS search."))
        if len(self.exact_terms) > 50 or any(
            not isinstance(v, str) or len(v) > 100 for v in self.exact_terms
        ):
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid fixed search terms."))

    def _drop_edited_legacy_text(self):
        """The original text of an old search applies only while its visible form is unchanged."""
        legacy = self.legacy_text
        if legacy is None:
            return
        from .expression_migration import legacy_display

        if not isinstance(legacy, str) or not legacy or len(legacy) > 1024:
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid original search text."))
        display = legacy_display(legacy, self.syntax)
        if self.text not in (display, display.strip()):
            self._set(legacy_text=None)

    def _quote_exact_terms(self):
        """Migration: quotes carry exact words in every entry point."""
        exact = {word.casefold() for word in self.exact_terms}

        def quoted(match):
            word = match[0]
            return '"' + word + '"' if not word.startswith('"') and word.casefold() in exact else word

        original = self.legacy_text if self.legacy_text is not None else self.text
        text = re.sub(r'"(?:\\.|[^"\\])*"|\S+', quoted, original)
        if len(text) > 1024:
            raise ConfigurationError(lambda: NasQueryTexts.tr("The quoted search text is too long."))
        if self.legacy_text is not None:
            from .expression_migration import legacy_display

            self._set(legacy_text=text)
            text = legacy_display(text, self.syntax)
        self._set(text=text, exact_terms=())

    def _normalize_word_terms(self):
        normalized = []
        for item in self.word_terms:
            if isinstance(item, dict):
                item = (item.get('word'), item.get('terms'))
            word, values = item
            if (not isinstance(word, str) or not word or len(word) > 100 or not isinstance(values, (list, tuple))
                    or not 1 <= len(values) <= 20
                    or any(not isinstance(value, str) or not value.strip() or len(value) > 100 for value in values)):
                raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid search words."))
            normalized.append((word, tuple(dict.fromkeys(value.strip() for value in values))))
        if len(normalized) > 50:
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid search words."))
        self._set(word_terms=tuple(normalized))

    @property
    def search_text(self):
        """Search text with "(word OR term …)" for each word from ``word_terms``."""
        text = self.legacy_text if self.legacy_text is not None else self.text
        if not self.word_terms:
            return text
        choices = {word.casefold(): terms for word, terms in self.word_terms}

        def term(value):
            return '"' + value.replace('"', '') + '"' if ' ' in value else value

        def replace_word(match):
            terms = choices.get(match[0].casefold())
            if not terms:
                return match[0]
            if len(terms) == 1:
                return term(terms[0])
            return '(' + ' OR '.join(term(value) for value in terms) + ')'

        return re.sub(r'"(?:\\.|[^"\\])*"|[^\s()]+', replace_word, text)

    def word_additions(self, word):
        """Additional terms searched for a word (without the word itself)."""
        terms = next((values for key, values in self.word_terms if key.casefold() == word.casefold()), ())
        return tuple(value for value in terms if value.casefold() != word.casefold())

    @property
    def photo_terms(self):
        return tuple((key, value) for key in ('photo_tag', 'photo_place', 'photo_person')
                     if (value := getattr(self, key).strip()))

    @property
    def has_photo_filters(self):
        return self.photos and bool(self.photo_terms or self.photo_concept or self.photo_album
                                    or self.photo_rating or self.photo_favorite)

    def summary_items(self, directory=None):
        """Every active NAS condition as its own plain-language item."""
        from .condition_text import SummaryItem, describe, condition_tooltip

        items = []
        if self.photos:
            items.append(SummaryItem('photos', self._photo_summary()))
        if self.labels:
            catalog = (directory or {}).get("labels", {})
            from .labels import label_names
            names = label_names(self.labels,catalog,failed=(directory or {}).get("labels_state")=="failed")
            #: Joins label names; keep the spaces.
            joiner = NasQueryTexts.tr(" and ") if self.label_match == "all" else NasQueryTexts.tr(" or ")
            #: %1 lists the selected Drive labels.
            items.append(SummaryItem("labels", NasQueryTexts.tr("Label: %1 (Drive only)").replace("%1", joiner.join(names))))
        if self.where in {"ordinary", "shared", "mydrive"}:
            title = {
                "ordinary": lambda: NasQueryTexts.tr("My and shared folders"),
                "shared": lambda: NasQueryTexts.tr("Shared with me"),
                "mydrive": lambda: NasQueryTexts.tr("My Drive files"),
            }[self.where]()
            #: %1 names the search area of an older saved search.
            items.append(SummaryItem("where", NasQueryTexts.tr("Saved search area: %1").replace("%1", title), editable=False))

        if self.kind != "all":
            items.append(
                SummaryItem(
                    "kind",
                    #: %1 is Files or Folders.
                    NasQueryTexts.tr("Result type: %1").replace("%1", NasQueryTexts.tr("Files") if self.kind == "files" else NasQueryTexts.tr("Folders")),
                    tooltip=NasQueryTexts.tr("Result type is a separate search parameter and cannot go into an OR group."),
                )
            )
        if self.extensions:
            items.append(SummaryItem("extensions", NasQueryTexts.tr("File extension: %1").replace("%1", self.extensions)))
        if self.date_from:
            items.append(SummaryItem("date_from", NasQueryTexts.tr("Modified from %1").replace("%1", self.date_from)))
        if self.date_to:
            items.append(SummaryItem("date_to", NasQueryTexts.tr("Modified until %1").replace("%1", self.date_to)))
        if self.min_kb or self.max_kb:
            items.append(
                SummaryItem(
                    "size",
                    #: Size range of an older saved search: %1 lower, %2 upper limit in KiB.
                    NasQueryTexts.tr("Size %1–%2 KiB").replace("%1", str(self.min_kb or "0")).replace(
                        "%2", str(self.max_kb) if self.max_kb else NasQueryTexts.tr("open")),
                )
            )
        if self.syntax == "boolean":
            items.append(
                SummaryItem(
                    "syntax",
                    NasQueryTexts.tr("Older search: AND/OR/NOT translated"),
                    editable=False,
                    tooltip=NasQueryTexts.tr('This saved search translates AND/OR/NOT itself into &&/||/!. Removing it sends the text unchanged, like new searches.'),
                )
            )
        for key, label in (
            ("content_all", lambda: NasQueryTexts.tr("Content contains all")),
            ("content_any", lambda: NasQueryTexts.tr("Content contains one")),
            ("content_none", lambda: NasQueryTexts.tr("Content without")),
            ("content_phrase", lambda: NasQueryTexts.tr("Content phrase")),
        ):
            if getattr(self, key):
                # Older saved searches only: removable, not created anew.
                items.append(
                    SummaryItem(
                        key,
                        #: A content condition of an older saved search: %1 its name, %2 its words.
                        NasQueryTexts.tr("%1: %2").replace("%2", getattr(self, key)).replace("%1", label()),
                        editable=False,
                        tooltip=NasQueryTexts.tr('From an older saved search. New content conditions belong in the search field.'),
                    )
                )
        for index, frozen in enumerate(self.extra_criteria):
            condition = thaw(frozen)
            items.append(
                SummaryItem(
                    "criterion",
                    describe(condition, directory),
                    index,
                    tooltip=condition_tooltip(condition),
                    group="group" in condition,
                )
            )
        return items

    def _photo_summary(self):
        labels = {
            #: Photo filter in a summary: %1 is a tag.
            'photo_tag': lambda: NasQueryTexts.tr('Tag %1'),
            #: Photo filter in a summary: %1 is a place.
            'photo_place': lambda: NasQueryTexts.tr('Place %1'),
            #: Photo filter in a summary: %1 is a person.
            'photo_person': lambda: NasQueryTexts.tr('Person %1'),
        }
        details = [labels[key]().replace('%1', value) for key, value in self.photo_terms]
        if self.photo_concept:
            details.append(NasQueryTexts.tr('Topic %1').replace('%1', self.photo_concept))
        if self.photo_album:
            details.append(NasQueryTexts.tr('Album %1').replace('%1', self.photo_album))
        if self.photo_rating:
            details.append(NasQueryTexts.tr('Rating from %1').replace('%1', str(self.photo_rating)))
        if self.photo_favorite:
            details.append(NasQueryTexts.tr('Favorites only'))
        terms = ', '.join(details)
        #: Summary of the photo filters: %1 lists them.
        return NasQueryTexts.tr('Synology Photos · %1').replace('%1', terms) if terms else 'Synology Photos'

    def summary(self, directory=None):
        parts = [item.text for item in self.summary_items(directory)]
        return " · ".join(parts) if parts else NasQueryTexts.tr("no further restrictions")

    def adapter(self):
        values = {
            key: getattr(self, key)
            for key in (
                "syntax",
                "content_all",
                "content_any",
                "content_none",
                "content_phrase",
                "kind",
                "extensions",
                "min_kb",
                "max_kb",
                "date_from",
                "date_to",
            )
        }
        return Filters.from_dict(
            dict(
                values,
                server_filters=True,
                extra_criteria=[dict(item) for item in self.extra_criteria],
            )
        )

    def criteria(self):
        return self.adapter().criteria()

    def keyword(self, text):
        if self.legacy_text is not None:
            from .expression_migration import legacy_compiler

            return legacy_compiler(self.syntax)(text)
        return self.adapter().keyword(text)

    def to_dict(self):
        values = asdict(self)
        for key in ('photos', 'photo_tag', 'photo_place', 'photo_person', 'photo_concept', 'photo_album',
                    'photo_rating', 'photo_favorite', 'legacy_text'):
            if not values[key]:
                values.pop(key)
        if not values["word_terms"]:
            values.pop("word_terms")
        else:
            values["word_terms"] = [{"word": word, "terms": list(terms)} for word, terms in self.word_terms]
        values["extra_criteria"] = [thaw(item) for item in self.extra_criteria]
        values["exact_terms"] = list(self.exact_terms)
        values["labels"] = list(self.labels)
        return values

    @classmethod
    def from_dict(cls, values):
        if not isinstance(values, dict) or set(values) - set(cls.__dataclass_fields__):
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid NAS search."))
        try:
            from .criteria_migration import unified

            return unified(cls(**values))
        except (TypeError, ValueError, AttributeError):
            raise ConfigurationError(lambda: NasQueryTexts.tr("Invalid NAS search.")) from None


@dataclass(frozen=True)
class DraftNasQuery:
    query: NasQuery = NasQuery()


@dataclass(frozen=True)
class ActiveNasQuery:
    query: NasQuery
    generation: int
    context_id: str
