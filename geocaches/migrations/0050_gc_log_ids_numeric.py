from django.db import migrations

from geocaches.gc_ref import canonical_gc_log_id


def gc_log_ids_to_numeric(apps, schema_editor):
    """Rewrite GL reference-code source_ids of GC logs to the numeric log id.

    The partner API used to store ``GL...`` codes while GPX/GSAK/website
    imports stored the numeric id, so one log could exist twice.  The two are
    the same number in base 31 (``geocaches.gc_ref``), so a GL row whose
    numeric twin already exists on the cache is a true duplicate: the GL row
    (fresher, from the API) survives and the numeric twin is deleted.
    """
    Log = apps.get_model("geocaches", "Log")

    gl_rows = list(
        Log.objects.filter(source="gc", source_id__startswith="GL")
        .values_list("pk", "geocache_id", "source_id", "is_local", "sequence_number")
    )
    for pk, geocache_id, source_id, is_local, sequence_number in gl_rows:
        numeric = canonical_gc_log_id(source_id)
        if numeric == source_id:
            continue
        updates = {"source_id": numeric}
        twin = (
            Log.objects.filter(geocache_id=geocache_id, source_id=numeric)
            .exclude(pk=pk).first()
        )
        if twin is not None:
            if twin.is_local and not is_local:
                updates["is_local"] = True
            if sequence_number is None and twin.sequence_number is not None:
                updates["sequence_number"] = twin.sequence_number
            twin.delete()
        Log.objects.filter(pk=pk).update(**updates)


class Migration(migrations.Migration):

    dependencies = [
        ("geocaches", "0049_adventure_lodestone_allowed"),
    ]

    operations = [
        migrations.RunPython(gc_log_ids_to_numeric, migrations.RunPython.noop),
    ]
