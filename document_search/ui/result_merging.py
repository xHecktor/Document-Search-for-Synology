"""Account-aware merging helpers for result rows and Photos references."""

def photo_row(previous, hit):
    """The row whose photo data is kept."""
    # When both rows come from Photos, the one with a real place wins; otherwise the
    # coordinates of the later row were lost and the photo counted as "without place".
    candidates = [item for item in (previous, hit) if item.from_photos] or [hit]
    return next((item for item in candidates if item.photo_coordinates and not item.photo_place_inferred),
                next((item for item in candidates if item.photo_coordinates), candidates[0]))


def merge_rows(previous_row, current_row):
    from dataclasses import replace
    previous, old_path = previous_row
    hit, path = current_row
    preferred, target = (hit, path) if previous.source != 'universal' and hit.source == 'universal' else (previous, old_path)
    matches = tuple(sorted(set(previous.variant_matches or (previous.variant_index,))
                           | set(hit.variant_matches or (hit.variant_index,))))
    name = any(item.match_source in {'name', 'both'} for item in (previous, hit))
    content = any(item.match_source in {'content', 'both'} for item in (previous, hit))
    source = 'both' if name and content else 'name' if name else 'content' if content else preferred.match_source
    snippets = tuple(dict.fromkeys((*previous.snippets, *hit.snippets)))[:10]
    accounts = tuple(dict.fromkeys((*previous.visible_accounts, *hit.visible_accounts)))
    universal = tuple(dict.fromkeys((*previous.universal_accounts, *hit.universal_accounts)))
    photos = photo_row(previous, hit)
    from ..search.result_filters import PHOTO_FACETS
    metadata = tuple(dict.fromkeys((*preferred.metadata, *photos.metadata))) if photos.from_photos else preferred.metadata
    # When the normal search finds the file too, it belongs to that search.
    # Two rows from spellings keep the kind and origin of the first one.
    both = bool(previous.spelling and hit.spelling)
    spelling = dict(spelling=previous.spelling if both else '', spelling_source=previous.spelling_source if both else '',
                    spelling_found=previous.spelling_found if both else '',
                    spelling_detail=previous.spelling_detail if both else '')
    return replace(preferred, variant_matches=matches, match_source=source, snippets=snippets, **spelling,
                   visible_accounts=accounts, universal_accounts=universal, metadata=metadata,
                   photo_taken=photos.photo_taken, photo_coordinates=photos.photo_coordinates,
                   photo_place_inferred=photos.photo_place_inferred, photo_revision=photos.photo_revision,
                   from_photos=photos.from_photos,
                   **{field: tuple(dict.fromkeys((*getattr(previous, field), *getattr(hit, field))))
                      for field in PHOTO_FACETS}), target

def photo_file_key(hit):
    from ..photos.api import photo_location

    if not hit.account_id:
        return None
    location = photo_location(hit, hit.account_username)
    return (hit.account_id, location) if location else None


def shown_position(model, hit, merge):
    """Position of the shown row that ``hit`` belongs to; None when it gets a row of its own."""
    index = model.row_positions.get(hit.result_key)
    # A row from the spelling variants search is not shown twice.
    if index is not None and (merge or model.rows[index][0].spelling):
        return index
    photo_key = photo_file_key(hit)
    if photo_key is None:
        return None
    index = model.photo_file_positions.get(photo_key)
    if index is not None and (hit.from_photos or model.rows[index][0].from_photos):
        return index
    return None


def append_merged_rows(model, rows, *, merge_variants=False):
    incoming = {}
    cache = getattr(model, 'cache', None)
    photo_rows_changed = False
    changed = set()
    for hit, path in rows:
        photo_rows_changed |= hit.from_photos
        key = hit.result_key
        merge = merge_variants or hit.merged_identity
        index = shown_position(model, hit, merge)
        if index is not None:
            original = model.rows[index][0]
            updated = merge_rows(model.rows[index], (hit, path))
            if original.result_key != updated[0].result_key:
                from dataclasses import replace
                updated = replace(updated[0], merged_identity=original.merged_identity), updated[1]
            model.row_positions[key] = index
            if updated == model.rows[index]:
                continue
            model.rows[index] = updated
            if cache is not None and original.result_key in cache.row_positions:
                cache.rows[cache.row_positions[original.result_key]] = updated
            changed.add(index)
        elif merge and key in incoming:
            incoming[key] = merge_rows(incoming[key], (hit, path))
        else:
            incoming[key if merge else len(incoming)] = hit, path
    if changed:
        # Send one update to the sorted proxy after all changed rows are in place.
        model.merging_rows = True
        model.merged_rows = sorted(changed)
        try:
            model.dataChanged.emit(model.index(min(changed), 0),
                                   model.index(max(changed), model.columnCount() - 1))
        finally:
            model.merging_rows = False
            model.merged_rows = ()
    added = list(incoming.values())
    if cache is not None:
        added = cache.append(added, cache.generation)
    model.insert_rows(added)
    if photo_rows_changed:
        model.update_photo_pairs()


def projected_photo_rows(model):
    return (row for index, row in enumerate(model.rows) if index not in model.photo_primary)


def photo_companions(model, hit):
    index = model.row_positions.get(hit.result_key)
    return tuple(model.rows[row] for row in model.photo_companions.get(index, ()))


def transfer_hits(model, rows):
    hits = {}
    for hit, _ in rows:
        hits.setdefault(hit.result_key, hit)
        for raw, _ in photo_companions(model, hit):
            hits.setdefault(raw.result_key, raw)
    return tuple(hits.values())


def update_photo_pairs(model):
    from ..photos.metadata import paired_photo_indices

    paired = paired_photo_indices(model.rows) if model.pair_photos else {}
    if paired == model.photo_primary:
        return
    previous = model.photo_companions
    model.photo_primary = paired
    model.photo_companions = {}
    for raw, primary in paired.items():
        model.photo_companions.setdefault(primary, []).append(raw)
    model.invalidate_photo_cells(previous.keys() ^ model.photo_companions.keys())
    model.photoPairsChanged.emit()
