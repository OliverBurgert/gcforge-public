"""Adventure Lab completion tracking."""

from django.utils import timezone


def is_al_parent(geocache) -> bool:
    """True if this cache is an Adventure Lab parent (the synthetic adventure row).

    Reads the denormalised ``Geocache.is_al_parent`` flag, which every AL writer
    maintains — previously this was derived from the absence of an ALStageDetail
    row, costing a query per call whenever the relation wasn't selected.
    """
    return bool(geocache.is_al_parent)


def ensure_not_al_parent_found(geocache) -> None:
    """Reject attempts to directly mark an Adventure Lab parent as found.

    AL parents track completion via the `completed` flag (set automatically when
    all stages are found).  `found` and `found_date` are mirrored onto the parent
    by recompute_adventure_completed() once completed=True; those are the only
    values that may produce found=True here without raising.
    """
    if geocache.found and is_al_parent(geocache) and not geocache.completed:
        raise ValueError(
            f"Cannot set found=True on Adventure Lab parent {geocache.al_code!r}. "
            "Mark individual stages as found; completed is set automatically."
        )


def recompute_adventure_completed(adventure) -> bool:
    """
    Check whether all stages of an Adventure are found and update the parent's
    `completed`, `found`, and `found_date` fields accordingly.

    When all stages are found:
      - `completed` is set to True
      - `found` is set to True (mirrors completed for list/filter/GPX compatibility)
      - `found_date` is set to the latest stage `found_date` (the date of the
        last stage log, as GC records it); only if no stage carries a date is it
        derived from `adventure.completion_date` (UTC, converted to local time)

    The stage dates come from the labs log's local wall-clock date, so they match
    geocaching.com. `completion_date` is a UTC instant: converting it to the
    server timezone can shift the day, e.g. a find logged 22:04 on the 18th
    US Pacific time would become the 19th in Europe/Berlin.

    Safe to call from importers and signals — only writes when values change.
    Returns True if the adventure is now complete.
    """
    stages = adventure.stages.filter(al_detail__isnull=False)
    if not stages.exists():
        return False
    all_found = not stages.filter(found=False).exists()
    parent = adventure.stages.filter(is_al_parent=True).first()
    if parent is None:
        return all_found

    update_fields = []

    if parent.completed != all_found:
        parent.completed = all_found
        update_fields.append("completed")

    if all_found:
        if not parent.found:
            parent.found = True
            update_fields.append("found")
        target_date = (
            stages.filter(found_date__isnull=False)
            .order_by("-found_date")
            .values_list("found_date", flat=True)
            .first()
        )
        completion_date = getattr(adventure, "completion_date", None)
        if target_date is None and completion_date:
            target_date = timezone.localtime(completion_date).date()
        if target_date is not None:
            if parent.found_date != target_date:
                parent.found_date = target_date
                update_fields.append("found_date")

    if update_fields:
        parent.save(update_fields=update_fields)

    return all_found
