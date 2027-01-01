from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from .models import Boleta, Comprobante
from .notificaciones import notificar_boletas


@require_GET
def lista_boletas(request):
    response = JsonResponse({'boletas': [{'numero': f'{numero:03d}', 'estado': estado} for numero, estado in Boleta.objects.order_by('numero').values_list('numero', 'estado')]})
    response['Cache-Control'] = 'no-store'
    return response


@staff_member_required
@require_GET
def comprobante(request, pk):
    if not request.user.has_perm('boletas.view_comprobante'):
        raise PermissionDenied
    comprobante = get_object_or_404(Comprobante, pk=pk)
    try:
        extension = comprobante.archivo.name.rsplit('.', 1)[-1].lower()
        tipos = {'pdf': 'application/pdf', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png'}
        tipo = tipos.get(extension, 'application/octet-stream')
        response = FileResponse(comprobante.archivo.open('rb'), as_attachment=extension not in tipos, content_type=tipo)
    except FileNotFoundError:
        raise Http404
    response['Cache-Control'] = 'private, no-store'
    response['Content-Security-Policy'] = "default-src 'none'; sandbox"
    response['X-Content-Type-Options'] = 'nosniff'
    return response



from django import forms
from django.db import OperationalError, transaction
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from .models import Persona, Solicitud
import json


class SolicitudForm(forms.Form):
    nombre = forms.CharField(max_length=150, strip=True)
    contacto = forms.CharField(max_length=150, strip=True)
    comprobante = forms.FileField(required=False, validators=Comprobante._meta.get_field('archivo').validators)

    def clean_comprobante(self):
        archivo = self.cleaned_data.get('comprobante')
        if archivo:
            validar_firma_comprobante(archivo)
        return archivo


def validar_firma_comprobante(archivo):
    inicio = archivo.read(12)
    archivo.seek(0)
    extension = archivo.name.rsplit('.', 1)[-1].lower()
    firmas = {'pdf': inicio.startswith(b'%PDF-'), 'png': inicio.startswith(b'\x89PNG\r\n\x1a\n'), 'jpg': inicio.startswith(b'\xff\xd8\xff'), 'jpeg': inicio.startswith(b'\xff\xd8\xff')}
    if not firmas.get(extension, False):
        raise forms.ValidationError('El archivo debe ser un PDF, JPG o PNG válido.')


class BoletasNoDisponibles(Exception):
    def __init__(self, numeros):
        self.numeros = numeros


@ensure_csrf_cookie
@never_cache
@require_GET
def csrf(request):
    return JsonResponse({'ok': True})


@require_POST
def crear_solicitud(request):
    try:
        if int(request.META.get('CONTENT_LENGTH') or 0) > 6 * 1024 * 1024:
            return JsonResponse({'error': 'El archivo es demasiado grande.'}, status=413)
    except ValueError:
        return JsonResponse({'error': 'Solicitud inválida.'}, status=400)
    form = SolicitudForm(request.POST, request.FILES)
    try:
        numeros = json.loads(request.POST.get('boletas', '[]'))
        if not isinstance(numeros, list) or not numeros or len(numeros) > 1000 or any(not isinstance(n, str) or len(n) != 3 or not n.isascii() or not n.isdigit() for n in numeros) or len(set(numeros)) != len(numeros):
            raise ValueError
        numeros = sorted(int(n) for n in numeros)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'Selecciona boletas válidas.'}, status=400)
    if not form.is_valid():
        return JsonResponse({'error': 'Revisa tu nombre, contacto y comprobante (PDF, JPG o PNG de hasta 5 MB).'}, status=400)
    archivo_guardado = None
    try:
        with transaction.atomic():
            persona = Persona.objects.create(nombre=form.cleaned_data['nombre'], contacto=form.cleaned_data['contacto'])
            solicitud = Solicitud.objects.create(persona=persona, numeros=[f'{n:03d}' for n in numeros])
            actualizadas = Boleta.objects.filter(numero__in=numeros, estado=Boleta.Estado.DISPONIBLE, persona__isnull=True).update(estado=Boleta.Estado.RESERVADA, persona=persona, solicitud=solicitud)
            if actualizadas != len(numeros):
                asignadas = set(Boleta.objects.filter(solicitud=solicitud).values_list('numero', flat=True))
                raise BoletasNoDisponibles([f'{n:03d}' for n in numeros if n not in asignadas])
            if form.cleaned_data['comprobante']:
                comprobante = Comprobante(persona=persona, archivo=form.cleaned_data['comprobante'])
                comprobante.save()
                archivo_guardado = comprobante.archivo
                solicitud.comprobante = comprobante
                solicitud.save(update_fields=['comprobante'])
            notificar_boletas()
    except BoletasNoDisponibles as exc:
        return JsonResponse({'error': 'Algunas boletas ya no están disponibles.', 'no_disponibles': exc.numeros}, status=409)
    except OperationalError:
        if archivo_guardado:
            archivo_guardado.delete(save=False)
        return JsonResponse({'error': 'No fue posible reservar ahora. Inténtalo de nuevo.'}, status=503)
    return JsonResponse({'id': solicitud.pk, 'boletas': [f'{n:03d}' for n in numeros]}, status=201)


def puede_elegir_aleatorias(user):
    return user.is_authenticated and user.is_active and user.is_staff and user.has_perm('boletas.change_boleta')


@require_GET
def estado_administrador(request):
    response = JsonResponse({'puede_elegir_aleatorias': puede_elegir_aleatorias(request.user)})
    response['Cache-Control'] = 'private, no-store'
    return response


@require_GET
def boletas_aleatorias(request):
    import random
    if not puede_elegir_aleatorias(request.user):
        return JsonResponse({'error': 'No autorizado.'}, status=403, headers={'Cache-Control': 'private, no-store'})
    try:
        cantidad = int(request.GET.get('cantidad', '1'))
        excluidos = request.GET.getlist('excluir')
        if not 1 <= cantidad <= 1000 or len(excluidos) > 1000 or any(len(n) != 3 or not n.isascii() or not n.isdigit() for n in excluidos):
            raise ValueError
    except ValueError:
        return JsonResponse({'error': 'Indica una cantidad válida.'}, status=400, headers={'Cache-Control': 'private, no-store'})
    numeros = list(Boleta.objects.filter(estado=Boleta.Estado.DISPONIBLE, persona__isnull=True).exclude(numero__in=[int(n) for n in excluidos]).values_list('numero', flat=True))
    if cantidad > len(numeros):
        return JsonResponse({'error': f'Solo quedan {len(numeros)} números disponibles para elegir.'}, status=400, headers={'Cache-Control': 'private, no-store'})
    elegidos = sorted(random.sample(numeros, cantidad))
    return JsonResponse({'boletas': [f'{n:03d}' for n in elegidos]}, headers={'Cache-Control': 'private, no-store'})
