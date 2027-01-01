from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook
from openpyxl.utils.exceptions import IllegalCharacterError

from .importacion import leer_excel
from .models import Boleta


def exportar_compras():
    """Genera y valida un archivo compatible con el importador existente."""
    boletas = Boleta.objects.filter(estado=Boleta.Estado.COMPRADA).select_related('persona').order_by('numero')
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Compras'
    hoja.append(['nombre', 'contacto', 'boleta'])
    for fila, boleta in enumerate(boletas, start=2):
        if not boleta.persona_id:
            raise ValidationError(f'La boleta {boleta.numero:03d} está comprada pero no tiene persona asignada.')
        try:
            # Forzar texto conserva los ceros y evita que Excel interprete fórmulas.
            for columna, valor in enumerate((boleta.persona.nombre, boleta.persona.contacto, f'{boleta.numero:03d}'), start=1):
                celda = hoja.cell(row=fila, column=columna, value=valor)
                celda.data_type = 's'
                celda.number_format = '@'
        except IllegalCharacterError as exc:
            raise ValidationError(f'Los datos de la boleta {boleta.numero:03d} contienen caracteres no admitidos en Excel.') from exc
    contenido = BytesIO()
    libro.save(contenido)
    libro.close()
    datos = contenido.getvalue()
    leer_excel(SimpleUploadedFile('compras.xlsx', datos))
    return datos
