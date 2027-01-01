"""Invalida la vista pública únicamente después de confirmar la transacción."""
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction


def notificar_boletas():
    def publicar():
        capa = get_channel_layer()
        if capa is not None:
            async_to_sync(capa.group_send)('boletas', {'type': 'boletas.actualizadas'})

    # Si Redis falla, la compra permanece guardada y el cliente vuelve a consultar la API.
    transaction.on_commit(publicar, robust=True)
