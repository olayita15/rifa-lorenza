from zipfile import BadZipFile, ZipFile
from xml.etree.ElementTree import ParseError

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .models import Boleta, Persona
from .notificaciones import notificar_boletas


def normalizar_contacto(valor):
    return ''.join(c for c in valor if c.isalnum()).casefold()


def leer_excel(archivo):
    if archivo.size > 1024 * 1024 or not archivo.name.lower().endswith('.xlsx'):
        raise ValidationError('Sube un archivo .xlsx de hasta 1 MB.')
    try:
        with ZipFile(archivo) as zip_file:
            if sum(info.file_size for info in zip_file.infolist()) > 10 * 1024 * 1024:
                raise ValidationError('El contenido del archivo es demasiado grande.')
        archivo.seek(0)
        libro = load_workbook(archivo, read_only=True, data_only=False, keep_links=False)
        hoja = libro.active
        filas = hoja.iter_rows()
        encabezados = next(filas, None)
        if not encabezados or [str(c.value or '').strip().lower() for c in encabezados[:3]] != ['nombre', 'contacto', 'boleta']:
            raise ValidationError('Las primeras columnas deben llamarse nombre, contacto y boleta.')
        grupos = {}
        numeros = set()
        nombres = {}
        contactos = {}
        for fila_num, fila in enumerate(filas, start=2):
            if fila_num > 1001:
                raise ValidationError('El archivo puede contener hasta 1.000 boletas.')
            celdas = list(fila[:3])
            if all(c.value is None for c in celdas):
                continue
            if len(celdas) < 3 or any(c.data_type == 'f' for c in celdas):
                raise ValidationError(f'Fila {fila_num}: no se permiten fórmulas ni campos incompletos.')
            nombre, contacto, numero = [c.value for c in celdas]
            if not isinstance(nombre, str) or not nombre.strip() or len(nombre.strip()) > 150 or not isinstance(contacto, str) or not contacto.strip() or len(contacto.strip()) > 150:
                raise ValidationError(f'Fila {fila_num}: nombre y contacto deben ser texto válido.')
            nombre, contacto = nombre.strip(), contacto.strip()
            if isinstance(numero, int) and not isinstance(numero, bool):
                valor = numero
            elif isinstance(numero, str) and numero.strip().isascii() and numero.strip().isdigit() and len(numero.strip()) <= 3:
                valor = int(numero.strip())
            else:
                raise ValidationError(f'Fila {fila_num}: la boleta debe ser un número de 000 a 999.')
            if not 0 <= valor <= 999 or valor in numeros:
                raise ValidationError(f'Fila {fila_num}: boleta {valor:03d} fuera de rango o repetida en el archivo.')
            numero_contacto = normalizar_contacto(contacto)
            if not numero_contacto:
                raise ValidationError(f'Fila {fila_num}: el contacto no es válido.')
            clave = (nombre.casefold(), numero_contacto)
            if (clave[0] in nombres and nombres[clave[0]] != clave) or (clave[1] in contactos and contactos[clave[1]] != clave):
                raise ValidationError(f'Fila {fila_num}: nombre o contacto aparece con datos diferentes.')
            nombres[clave[0]] = clave
            contactos[clave[1]] = clave
            grupos.setdefault(clave, {'nombre': nombre, 'contacto': contacto, 'boletas': []})['boletas'].append(valor)
            numeros.add(valor)
        libro.close()
    except (BadZipFile, InvalidFileException, ParseError, OSError, KeyError, ValueError, TypeError) as exc:
        raise ValidationError('El archivo no es un Excel .xlsx válido.') from exc
    if not grupos:
        raise ValidationError('El archivo no contiene compras.')
    return list(grupos.values())


def importar_compras(archivo):
    registros = leer_excel(archivo)
    numeros = {n for registro in registros for n in registro['boletas']}
    with transaction.atomic():
        personas = list(Persona.objects.select_for_update().all())
        boletas = {b.numero: b for b in Boleta.objects.select_for_update().filter(numero__in=numeros)}
        if set(boletas) != numeros:
            raise ValidationError('Faltan boletas en el sistema; no se importó nada.')
        cambios = []
        for registro in registros:
            nombre, contacto = registro['nombre'], registro['contacto']
            coincidencias = [p for p in personas if p.nombre.strip().casefold() == nombre.casefold() or normalizar_contacto(p.contacto) == normalizar_contacto(contacto)]
            if len(coincidencias) > 1 or (coincidencias and (coincidencias[0].nombre.strip().casefold() != nombre.casefold() or normalizar_contacto(coincidencias[0].contacto) != normalizar_contacto(contacto))):
                raise ValidationError(f'Posible persona duplicada: {nombre}. Revisa el registro antes de importar.')
            persona = coincidencias[0] if coincidencias else None
            conflictos = [n for n in registro['boletas'] if not (boletas[n].estado == 'disponible' and boletas[n].persona_id is None and boletas[n].solicitud_id is None) and not (persona and boletas[n].estado == 'comprada' and boletas[n].persona_id == persona.pk)]
            if conflictos:
                raise ValidationError(f"Boletas ocupadas: {', '.join(f'{n:03d}' for n in conflictos)}. No se importó nada.")
            cambios.append((registro, persona))
        hubo_cambios = False
        for registro, persona in cambios:
            if persona is None:
                persona = Persona.objects.create(nombre=registro['nombre'], contacto=registro['contacto'])
            for numero in registro['boletas']:
                boleta = boletas[numero]
                if boleta.estado == 'comprada' and boleta.persona_id == persona.pk:
                    continue
                actualizada = Boleta.objects.filter(pk=boleta.pk, estado='disponible', persona__isnull=True, solicitud__isnull=True).update(persona=persona, estado='comprada', actualizada=timezone.now())
                if actualizada != 1:
                    raise ValidationError(f'La boleta {numero:03d} dejó de estar disponible. No se importó nada.')
                hubo_cambios = True
        if hubo_cambios:
            notificar_boletas()
    return len(registros), len(numeros)
