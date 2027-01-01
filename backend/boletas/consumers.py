from channels.generic.websocket import AsyncJsonWebsocketConsumer


class BoletasConsumer(AsyncJsonWebsocketConsumer):
    """Solo anuncia cambios públicos; los datos se consultan por la API."""

    async def connect(self):
        await self.channel_layer.group_add('boletas', self.channel_name)
        await self.accept()

    async def receive(self, text_data=None, bytes_data=None):
        # El canal es solo de lectura; ningún cliente puede publicar avisos.
        await self.close(code=1008)

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard('boletas', self.channel_name)

    async def boletas_actualizadas(self, event):
        await self.send_json({'tipo': 'boletas_actualizadas'})
