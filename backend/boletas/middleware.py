"""Límites compartidos por los procesos de Django, sin guardar IP en claro."""
import hashlib
import hmac
import ipaddress
import secrets
import time

from django.conf import settings
from django.db import DatabaseError
from django.db.models import F
from django.http import HttpResponse, JsonResponse

from .models import LimiteIntentos


class LimiteIntentosMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method != 'POST':
            return self.get_response(request)
        if request.path == '/api/solicitudes/':
            categoria, limite, periodo = 'solicitud', 10, 900
        elif request.path == '/admin/login/':
            categoria, limite, periodo = 'admin', 10, 900
        else:
            return self.get_response(request)

        ip = request.META.get('REMOTE_ADDR', '')
        if settings.TRUST_PROXY_CLIENT_IP:
            ip = request.META.get('HTTP_X_REAL_IP', ip)
        try:
            ip = str(ipaddress.ip_address(ip))
        except ValueError:
            ip = 'desconocida'
        clave = hmac.new(settings.SECRET_KEY.encode(), ip.encode(), hashlib.sha256).hexdigest()
        ahora = int(time.time())
        ventana = ahora // periodo
        try:
            LimiteIntentos.objects.get_or_create(clave=clave, categoria=categoria, ventana=ventana)
            permitido = LimiteIntentos.objects.filter(
                clave=clave, categoria=categoria, ventana=ventana, cantidad__lt=limite,
            ).update(cantidad=F('cantidad') + 1)
            if secrets.randbelow(100) == 0:
                LimiteIntentos.objects.filter(ventana__lt=ventana - 1).delete()
        except DatabaseError:
            return HttpResponse('Servicio temporalmente no disponible.', status=503)
        if not permitido:
            mensaje = 'Demasiados intentos. Espera unos minutos antes de volver a intentarlo.'
            response = JsonResponse({'error': mensaje}, status=429) if categoria == 'solicitud' else HttpResponse(mensaje, status=429)
            response['Retry-After'] = str(periodo - ahora % periodo)
            response['Cache-Control'] = 'no-store'
            return response
        return self.get_response(request)
