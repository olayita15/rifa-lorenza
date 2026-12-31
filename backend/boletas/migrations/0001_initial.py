from django.db import migrations, models
import django.core.validators
import boletas.models


def crear_boletas(apps, schema_editor):
    Boleta = apps.get_model('boletas', 'Boleta')
    Boleta.objects.bulk_create([Boleta(numero=i) for i in range(1000)], ignore_conflicts=True)


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name='Boleta', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('numero', models.PositiveSmallIntegerField(unique=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(999)], verbose_name='número')),
            ('estado', models.CharField(choices=[('disponible', 'Disponible'), ('reservada', 'Reservada'), ('comprada', 'Comprada')], default='disponible', max_length=10)),
            ('nombre', models.CharField(blank=True, max_length=150, verbose_name='nombre del comprador')),
            ('telefono', models.CharField(blank=True, max_length=30, verbose_name='teléfono de contacto')),
            ('comprobante', models.FileField(blank=True, upload_to=boletas.models.ruta_comprobante, validators=[django.core.validators.FileExtensionValidator(['jpg', 'jpeg', 'png', 'pdf']), boletas.models.validar_tamano])),
            ('actualizada', models.DateTimeField(auto_now=True, verbose_name='última actualización')),
        ], options={'verbose_name': 'boleta', 'verbose_name_plural': 'boletas', 'ordering': ['numero']}),
        migrations.AddConstraint(model_name='boleta', constraint=models.CheckConstraint(check=models.Q(('numero__gte', 0), ('numero__lte', 999)), name='numero_entre_0_y_999')),
        migrations.RunPython(crear_boletas, migrations.RunPython.noop),
    ]
