from django.db import migrations


def fill(apps, _):
    """Messages stored before the mirror existed: incoming (Inbound) and sent (Outbound) become WaMsg rows once."""
    Inbound, Outbound, WaMsg = apps.get_model("automation", "Inbound"), apps.get_model("automation", "Outbound"), apps.get_model("inbox", "WaMsg")
    for i in Inbound.objects.filter(contact__account__kind="wa", kind="dm").iterator():
        WaMsg.objects.get_or_create(wa_id=(i.wa_msg_id or f"old-in-{i.pk}")[:64], defaults=dict(contact_id=i.contact_id, mine=False, text=i.text, at=i.created))
    for o in Outbound.objects.filter(contact__account__kind="wa", status="sent").iterator():
        WaMsg.objects.get_or_create(wa_id=((o.extra or {}).get("wa_id") or f"old-out-{o.pk}")[:64],
                                    defaults=dict(contact_id=o.contact_id, mine=True, text=o.text, at=o.sent_at or o.due_at, status=1, via="manual" if o.manual else "bot"))


class Migration(migrations.Migration):
    dependencies = [("inbox", "0002_wamsg"), ("automation", "__latest__")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
