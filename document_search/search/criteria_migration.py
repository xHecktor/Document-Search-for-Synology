"""Lossless migration of legacy NAS fields into the shared condition sequence."""

from dataclasses import replace


def unified(query):
    if not any(
        (query.extensions, query.min_kb, query.max_kb, query.date_from, query.date_to)
    ):
        return query
    from .criteria import encode, compile_criteria

    conditions = [dict(item) for item in query.extra_criteria]
    generated = []

    def add(field, operator, value, end="", **extra):
        generated.append(
            dict(field=field, operator=operator, value=value, end=end, **extra)
        )

    if query.extensions:
        add("SYNOMDExtension", "exact", query.extensions)
    if query.min_kb or query.max_kb:
        add(
            "SYNOMDFSSize",
            "range",
            str(query.min_kb * 1024),
            str(query.max_kb * 1024) if query.max_kb else "",
            display_unit="1024",
            display_unit_end="1024",
        )
    if query.date_from or query.date_to:
        # Preserve the previous wire bounds exactly, including its finite upper
        # sentinel. These markers survive only while this row stays unchanged.
        extra = {}
        if not query.date_from:
            extra["legacy_lower"] = "0"
        if not query.date_to:
            extra["legacy_upper"] = "2147483647"
        add(
            "SYNOMDContentModificationDate",
            "range",
            query.date_from,
            query.date_to,
            **extra,
        )
    # Only generated duplicates are suppressed. Explicit repeated conditions stay.
    existing = compile_criteria(conditions)
    conditions = [
        item for item in generated if encode(item) not in existing
    ] + conditions
    return replace(
        query,
        extensions="",
        min_kb=0,
        max_kb=0,
        date_from="",
        date_to="",
        extra_criteria=tuple(conditions),
    )
