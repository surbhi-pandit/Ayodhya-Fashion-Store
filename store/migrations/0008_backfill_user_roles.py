from django.db import migrations


def backfill_user_roles(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    CustomerProfile = apps.get_model('store', 'CustomerProfile')
    for user in User.objects.all():
        target_role = 'ADMIN' if (user.is_superuser or user.is_staff) else 'CUSTOMER'
        profile, created = CustomerProfile.objects.get_or_create(
            user_id=user.id,
            defaults={'role': target_role, 'referral_code': f'AF-{user.username[:4].upper()}-{user.id:04d}'},
        )
        if not created and profile.role != target_role and (user.is_superuser or user.is_staff):
            profile.role = 'ADMIN'
            profile.save(update_fields=['role'])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0007_customerprofile_role_seller_product_seller'),
    ]

    operations = [
        migrations.RunPython(backfill_user_roles, noop_reverse),
    ]
