from pathlib import Path
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, FileExtensionValidator
from django.db import models


def ruta_comprobante(instance, filename):
    return f'comprobantes/{uuid4().hex}{Path(filename).suffix.lower()}'


def validar_tamano(archivo):
    if archivo.size > 5 * 1024 * 1024:
        raise ValidationError('El comprobante no puede superar 5 MB.')


class Persona(models.Model):
    nombre = models.CharField(max_length=150)
    contacto = models.CharField('teléfono o usuario de WhatsApp', max_length=150)

    class Meta:
        ordering = ['nombre', 'pk']
        verbose_name = 'persona'
        verbose_name_plural = 'personas'

    @property
    def cantidad_comprada(self):
        if not self.pk:
            return 0
        if hasattr(self, 'total_compradas'):
            return self.total_compradas
        return self.boletas.filter(estado=Boleta.Estado.COMPRADA).count()

    @property
    def categoria_premio(self):
        cantidad = self.cantidad_comprada
        if cantidad == 0:
            return 'Sin compra aprobada'
        if cantidad >= 3:
            return 'Tres premios'
        return 'Premio principal'

    def __str__(self):
        return f'{self.nombre} ({self.contacto})'


class Boleta(models.Model):
    class Estado(models.TextChoices):
        DISPONIBLE = 'disponible', 'Disponible'
        RESERVADA = 'reservada', 'Reservada'
        COMPRADA = 'comprada', 'Comprada'

    numero = models.PositiveSmallIntegerField('número', unique=True, validators=[MinValueValidator(0), MaxValueValidator(999)])
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.DISPONIBLE)
    persona = models.ForeignKey(Persona, verbose_name='persona', on_delete=models.PROTECT, related_name='boletas', null=True, blank=True)
    solicitud = models.ForeignKey('Solicitud', on_delete=models.PROTECT, null=True, blank=True, related_name='boletas')
    actualizada = models.DateTimeField('última actualización', auto_now=True)

    class Meta:
        ordering = ['numero']
        constraints = [models.CheckConstraint(check=models.Q(numero__gte=0, numero__lte=999), name='numero_entre_0_y_999')]
        verbose_name = 'boleta'
        verbose_name_plural = 'boletas'

    def clean(self):
        super().clean()
        if self.estado != self.Estado.DISPONIBLE and not self.persona_id:
            raise ValidationError({'persona': 'Selecciona una persona para una boleta reservada o comprada.'})
        if self.estado == self.Estado.DISPONIBLE and self.persona_id:
            raise ValidationError({'persona': 'Una boleta disponible no puede estar asignada a una persona.'})

    def __str__(self):
        return f'{self.numero:03d}'


class Comprobante(models.Model):
    persona = models.ForeignKey(Persona, on_delete=models.PROTECT, related_name='comprobantes')
    archivo = models.FileField('comprobante', upload_to=ruta_comprobante, validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'pdf']), validar_tamano])
    creado = models.DateTimeField('fecha de carga', auto_now_add=True)

    class Meta:
        ordering = ['-creado']
        verbose_name = 'comprobante de pago'
        verbose_name_plural = 'comprobantes de pago'

    def __str__(self):
        return f'Comprobante de {self.persona}'


class Solicitud(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        APROBADA = 'aprobada', 'Aprobada'
        RECHAZADA = 'rechazada', 'Rechazada'

    persona = models.ForeignKey(Persona, on_delete=models.PROTECT, related_name='solicitudes')
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    numeros = models.JSONField(default=list)
    creada = models.DateTimeField(auto_now_add=True)
    comprobante = models.ForeignKey(Comprobante, on_delete=models.PROTECT, null=True, blank=True, related_name='solicitudes')

    class Meta:
        ordering = ['-creada']
        verbose_name = 'solicitud'
        verbose_name_plural = 'solicitudes'

    def __str__(self):
        return f'Solicitud {self.pk} · {self.persona.nombre}'


class LimiteIntentos(models.Model):
    clave = models.CharField(max_length=64)
    categoria = models.CharField(max_length=20)
    ventana = models.BigIntegerField()
    cantidad = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['clave', 'categoria', 'ventana'], name='limite_intentos_unico')]
