"""Entrada ASGI para las páginas de Django y la disponibilidad en vivo."""
import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

from django.core.asgi import get_asgi_application

django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.urls import path
from boletas.consumers import BoletasConsumer

application = ProtocolTypeRouter({
    'http': django_asgi_app,
    'websocket': AllowedHostsOriginValidator(URLRouter([
        path('ws/boletas/', BoletasConsumer.as_asgi()),
    ])),
})
