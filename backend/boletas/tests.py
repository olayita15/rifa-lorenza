import json
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from .models import Boleta, Comprobante, Persona


class BoletaTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('admin', 'admin@example.com', 'prueba-segura-123')

    def test_lista_publica_solo_muestra_numero_y_estado(self):
        persona = Persona.objects.create(nombre='Cliente privado', contacto='1234567')
        Boleta.objects.filter(numero=7).update(estado='comprada', persona=persona)
        response = self.client.get(reverse('lista_boletas'))
        data = response.json()['boletas']
        self.assertEqual(len(data), 1000)
        self.assertEqual(data[7], {'numero': '007', 'estado': 'comprada'})
        self.assertNotContains(response, 'Cliente privado')
        self.assertNotContains(response, '1234567')
        self.assertEqual(data[0]['numero'], '000')
        self.assertEqual(data[-1]['numero'], '999')

    def test_reserva_requiere_persona(self):
        boleta = Boleta.objects.get(numero=1)
        boleta.estado = Boleta.Estado.RESERVADA
        with self.assertRaises(ValidationError):
            boleta.full_clean()

    def test_comprobante_requiere_usuario_autorizado(self):
        persona = Persona.objects.create(nombre='Ana', contacto='@ana')
        comprobante = Comprobante.objects.create(persona=persona, archivo=SimpleUploadedFile('prueba.pdf', b'%PDF-1.4 test'))
        self.addCleanup(comprobante.archivo.delete, False)
        url = reverse('comprobante', args=[comprobante.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('inline', response['Content-Disposition'])
        self.assertEqual(response['Content-Type'], 'application/pdf')
        response.close()

    def test_administrador_registra_varias_boletas_y_comprobante(self):
        self.client.force_login(self.user)
        boletas = list(Boleta.objects.filter(numero__in=[3, 4]))
        archivo = SimpleUploadedFile('recibo.pdf', b'%PDF-1.4 prueba', content_type='application/pdf')
        response = self.client.post(reverse('admin:boletas_persona_add'), {
            'nombre': 'Ana', 'contacto': '@ana', 'boletas': [b.pk for b in boletas],
            'comprobantes-TOTAL_FORMS': '1', 'comprobantes-INITIAL_FORMS': '0',
            'comprobantes-MIN_NUM_FORMS': '0', 'comprobantes-MAX_NUM_FORMS': '1000',
            'comprobantes-0-archivo': archivo, '_save': 'Guardar',
        })
        self.assertEqual(response.status_code, 302, response.context and response.context.get('errors'))
        persona = Persona.objects.get(nombre='Ana')
        self.assertEqual(list(persona.boletas.values_list('numero', flat=True)), [3, 4])
        self.assertEqual(persona.boletas.filter(estado='comprada').count(), 2)
        comprobante = persona.comprobantes.get()
        self.addCleanup(comprobante.archivo.delete, False)

    def test_paginas_del_panel_cargan(self):
        self.client.force_login(self.user)
        boleta = Boleta.objects.get(numero=0)
        for url in (reverse('admin:index'), reverse('admin:boletas_persona_add'), reverse('admin:boletas_boleta_changelist'), reverse('admin:boletas_boleta_change', args=[boleta.pk])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_solicitud_reserva_y_conflicto_no_guarda_parcial(self):
        import json
        from .models import Solicitud
        url = reverse('crear_solicitud')
        primera = self.client.post(url, {'nombre': 'Ana', 'contacto': '3001234567', 'boletas': json.dumps(['003', '004'])})
        self.assertEqual(primera.status_code, 201)
        solicitud = Solicitud.objects.get(pk=primera.json()['id'])
        self.assertEqual(solicitud.estado, 'pendiente')
        self.assertEqual(solicitud.boletas.filter(estado='reservada').count(), 2)
        conflicto = self.client.post(url, {'nombre': 'Otro', 'contacto': '3000000000', 'boletas': json.dumps(['004', '005'])})
        self.assertEqual(conflicto.status_code, 409)
        self.assertEqual(conflicto.json()['no_disponibles'], ['004'])
        self.assertEqual(Boleta.objects.get(numero=5).estado, 'disponible')
        self.assertFalse(Persona.objects.filter(nombre='Otro').exists())

    def test_solicitud_y_aprobacion_o_rechazo(self):
        import json
        from .models import Solicitud
        self.client.force_login(self.user)
        url = reverse('crear_solicitud')
        for numero, accion, esperado in [('008', 'aprobar', 'comprada'), ('009', 'rechazar', 'disponible')]:
            response = self.client.post(url, {'nombre': 'Ana', 'contacto': '@ana', 'boletas': json.dumps([numero])})
            self.assertEqual(response.status_code, 201)
            solicitud = Solicitud.objects.get(pk=response.json()['id'])
            response = self.client.post(reverse('admin:boletas_solicitud_changelist'), {'action': accion, '_selected_action': [solicitud.pk]})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(Boleta.objects.get(numero=int(numero)).estado, esperado)
            solicitud.refresh_from_db()
            self.assertEqual(solicitud.numeros, [numero])
            self.assertEqual(solicitud.estado, 'aprobada' if accion == 'aprobar' else 'rechazada')

    def test_solicitud_rechaza_archivo_que_no_coincide(self):
        import json
        archivo = SimpleUploadedFile('falso.pdf', b'contenido no es pdf', content_type='application/pdf')
        response = self.client.post(reverse('crear_solicitud'), {'nombre': 'Ana', 'contacto': '@ana', 'boletas': json.dumps(['007']), 'comprobante': archivo})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Boleta.objects.get(numero=7).estado, 'disponible')

    def test_solicitud_con_comprobante_y_reserva_no_alterada_en_ficha_persona(self):
        import json
        from .models import Solicitud
        archivo = SimpleUploadedFile('recibo.pdf', b'%PDF-1.4 contenido', content_type='application/pdf')
        response = self.client.post(reverse('crear_solicitud'), {'nombre': 'Ana', 'contacto': '@ana', 'boletas': json.dumps(['010']), 'comprobante': archivo})
        self.assertEqual(response.status_code, 201)
        solicitud = Solicitud.objects.get(pk=response.json()['id'])
        self.assertTrue(solicitud.comprobante_id)
        self.addCleanup(solicitud.comprobante.archivo.delete, False)
        self.client.force_login(self.user)
        response = self.client.post(reverse('admin:boletas_persona_change', args=[solicitud.persona_id]), {
            'nombre': 'Ana', 'contacto': '@ana',
            'comprobantes-TOTAL_FORMS': '1', 'comprobantes-INITIAL_FORMS': '1',
            'comprobantes-MIN_NUM_FORMS': '0', 'comprobantes-MAX_NUM_FORMS': '1000',
            'comprobantes-0-id': solicitud.comprobante_id, 'comprobantes-0-persona': solicitud.persona_id,
            '_save': 'Guardar',
        })
        self.assertEqual(response.status_code, 302)
        boleta = Boleta.objects.get(numero=10)
        self.assertEqual((boleta.estado, boleta.solicitud_id), ('reservada', solicitud.pk))

    def test_admin_indica_numero_ocupado_y_conserva_datos(self):
        self.client.force_login(self.user)
        anterior = Persona.objects.create(nombre='Otro', contacto='otro')
        ocupada = Boleta.objects.get(numero=12)
        libre = Boleta.objects.get(numero=13)
        Boleta.objects.filter(pk=ocupada.pk).update(estado='comprada', persona=anterior)
        datos = {
            'nombre': 'Ana Pérez', 'contacto': '@ana', 'boletas': [ocupada.pk, libre.pk],
            'comprobantes-TOTAL_FORMS': '1', 'comprobantes-INITIAL_FORMS': '0',
            'comprobantes-MIN_NUM_FORMS': '0', 'comprobantes-MAX_NUM_FORMS': '1000',
            '_save': 'Guardar',
        }
        url = reverse('admin:boletas_persona_add')
        response = self.client.post(url, datos)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '012')
        self.assertContains(response, 'Ana Pérez')
        self.assertContains(response, '@ana')
        self.assertFalse(Persona.objects.filter(nombre='Ana Pérez').exists())
        self.assertEqual(Boleta.objects.get(pk=libre.pk).estado, 'disponible')
        datos['boletas'] = [libre.pk]
        response = self.client.post(url, datos)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Boleta.objects.get(pk=libre.pk).persona.nombre, 'Ana Pérez')
        self.assertEqual(Boleta.objects.get(pk=ocupada.pk).persona, anterior)

    def test_admin_devuelve_formulario_si_hay_conflicto_al_guardar(self):
        from unittest.mock import patch
        from .admin import BoletasOcupadas, PersonaAdmin
        self.client.force_login(self.user)
        libre = Boleta.objects.get(numero=14)
        datos = {
            'nombre': 'Ana', 'contacto': '300123', 'boletas': [libre.pk],
            'comprobantes-TOTAL_FORMS': '1', 'comprobantes-INITIAL_FORMS': '0',
            'comprobantes-MIN_NUM_FORMS': '0', 'comprobantes-MAX_NUM_FORMS': '1000',
            '_save': 'Guardar',
        }
        with patch.object(PersonaAdmin, 'save_related', side_effect=BoletasOcupadas(['014'])):
            response = self.client.post(reverse('admin:boletas_persona_add'), datos)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '014')
        self.assertContains(response, '300123')
        self.assertFalse(Persona.objects.filter(nombre='Ana').exists())

    def test_aleatorias_solo_para_administrador_y_sin_ocupadas(self):
        url = reverse('boletas_aleatorias')
        response = self.client.get(url, {'cantidad': 1})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.client.get(reverse('estado_administrador')).json()['puede_elegir_aleatorias'])
        visitante = get_user_model().objects.create_user('visitante', password='una-clave-123')
        self.client.force_login(visitante)
        self.assertEqual(self.client.get(url, {'cantidad': 1}).status_code, 403)
        self.client.force_login(self.user)
        self.assertTrue(self.client.get(reverse('estado_administrador')).json()['puede_elegir_aleatorias'])
        Boleta.objects.exclude(numero__in=[1, 2, 3]).update(estado='comprada')
        response = self.client.get(url, {'cantidad': 2, 'excluir': '002'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['boletas'], ['001', '003'])
        self.assertEqual(Boleta.objects.filter(estado='disponible').count(), 3)
        self.assertEqual(self.client.get(url, {'cantidad': 4}).status_code, 400)
        self.assertEqual(self.client.get(url, {'cantidad': 0}).status_code, 400)
        self.assertEqual(response['Cache-Control'], 'private, no-store')

    def test_el_formulario_de_persona_incluye_herramienta_aleatoria(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('admin:boletas_persona_add'))
        self.assertContains(response, 'boletas/aleatorias.js')

    def test_categoria_por_compras_aprobadas_y_reservas_no_cuentan(self):
        persona = Persona.objects.create(nombre='Ana', contacto='123')
        self.assertEqual(persona.categoria_premio, 'Sin compra aprobada')
        Boleta.objects.filter(numero__in=[10, 11]).update(persona=persona, estado='comprada')
        Boleta.objects.filter(numero=12).update(persona=persona, estado='reservada')
        self.assertEqual(persona.cantidad_comprada, 2)
        self.assertEqual(persona.categoria_premio, 'Premio principal')
        Boleta.objects.filter(numero=12).update(estado='comprada')
        self.assertEqual(persona.categoria_premio, 'Tres premios')
        Boleta.objects.filter(numero=12).update(persona=None, estado='disponible')
        self.assertEqual(persona.categoria_premio, 'Premio principal')

    def test_admin_filtra_categoria_de_premio(self):
        self.client.force_login(self.user)
        principal = Persona.objects.create(nombre='Premio Principal', contacto='111')
        tres = Persona.objects.create(nombre='Todos Los Premios', contacto='222')
        pendiente = Persona.objects.create(nombre='Pendiente Sin Compra', contacto='333')
        Boleta.objects.filter(numero__in=[20, 21]).update(persona=principal, estado='comprada')
        Boleta.objects.filter(numero__in=[22, 23, 24]).update(persona=tres, estado='comprada')
        Boleta.objects.filter(numero__in=[25, 26, 27]).update(persona=pendiente, estado='reservada')
        url = reverse('admin:boletas_persona_changelist')
        response = self.client.get(url, {'categoria_premio': 'tres'})
        self.assertContains(response, 'Todos Los Premios')
        self.assertNotContains(response, 'Premio Principal')
        self.assertNotContains(response, 'Pendiente Sin Compra')
        response = self.client.get(url, {'categoria_premio': 'principal'})
        self.assertContains(response, 'Premio Principal')
        self.assertNotContains(response, 'Todos Los Premios')
        response = self.client.get(url, {'categoria_premio': 'sin_compra'})
        self.assertContains(response, 'Pendiente Sin Compra')
        response = self.client.get(reverse('admin:boletas_persona_change', args=[tres.pk]))
        self.assertContains(response, 'Tres premios')



    def test_importar_excel_admin_es_privado_repetible_y_atomico(self):
        from io import BytesIO
        from openpyxl import Workbook

        def archivo(filas):
            libro = Workbook()
            hoja = libro.active
            hoja.append(['nombre', 'contacto', 'boleta'])
            for fila in filas:
                hoja.append(fila)
            contenido = BytesIO()
            libro.save(contenido)
            return SimpleUploadedFile('compras.xlsx', contenido.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

        url = reverse('admin:boletas_persona_importar')
        self.assertEqual(self.client.get(url).status_code, 302)
        visitante = get_user_model().objects.create_user('visitante', password='prueba-segura')
        self.client.force_login(visitante)
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('admin:boletas_persona_changelist')), 'Importar Excel')
        self.assertEqual(self.client.get(url).status_code, 200)
        filas = [('Ana', '@ana', 31), ('Ana', '@ana', 32)]
        for _ in range(2):
            self.assertEqual(self.client.post(url, {'archivo': archivo(filas)}).status_code, 302)
        self.assertEqual(Persona.objects.filter(nombre='Ana').count(), 1)
        self.assertEqual(Boleta.objects.filter(persona__nombre='Ana', estado='comprada').count(), 2)
        response = self.client.post(url, {'archivo': archivo([('Luis', '@luis', 33), ('Otra', '@otra', 31)])})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '031')
        self.assertFalse(Persona.objects.filter(nombre='Luis').exists())
        self.assertEqual(Boleta.objects.get(numero=33).estado, 'disponible')
        response = self.client.post(url, {'archivo': SimpleUploadedFile('falso.xlsx', b'no es excel')})
        self.assertContains(response, 'no es un Excel')

    def test_exportar_excel_permite_importar_compras_y_excluye_reservas(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from .importacion import importar_compras

        persona = Persona.objects.create(nombre='=Cliente', contacto='+573001234567')
        Boleta.objects.filter(numero__in=[7, 101]).update(estado='comprada', persona=persona)
        Boleta.objects.filter(numero=8).update(estado='reservada', persona=persona)
        url = reverse('admin:boletas_persona_exportar')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('admin:boletas_persona_changelist')), 'Exportar compras a Excel')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertIn('no-store', response['Cache-Control'])
        libro = load_workbook(BytesIO(response.content), data_only=False)
        filas = list(libro.active.iter_rows())
        self.assertEqual([[c.value for c in fila] for fila in filas], [
            ['nombre', 'contacto', 'boleta'],
            ['=Cliente', '+573001234567', '007'],
            ['=Cliente', '+573001234567', '101'],
        ])
        self.assertEqual(filas[1][0].data_type, 's')
        libro.close()
        Boleta.objects.filter(numero__in=[7, 8, 101]).update(estado='disponible', persona=None)
        persona.delete()
        personas, boletas = importar_compras(SimpleUploadedFile('compras.xlsx', response.content))
        self.assertEqual((personas, boletas), (1, 2))
        self.assertEqual(list(Boleta.objects.filter(estado='comprada').values_list('numero', flat=True)), [7, 101])
        self.assertEqual(Boleta.objects.get(numero=8).estado, 'disponible')

    def test_exportacion_exige_permisos_y_detecta_datos_incompatibles(self):
        from django.contrib.auth.models import Permission
        usuario = get_user_model().objects.create_user('personal', password='clave', is_staff=True)
        usuario.user_permissions.add(Permission.objects.get(codename='view_persona'))
        url = reverse('admin:boletas_persona_exportar')
        self.client.force_login(usuario)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.user)
        response = self.client.get(url, follow=True)
        self.assertContains(response, 'El archivo no contiene compras')
        persona1 = Persona.objects.create(nombre='Ana', contacto='@ana')
        persona2 = Persona.objects.create(nombre='Ana', contacto='@otro')
        Boleta.objects.filter(numero=3).update(estado='comprada', persona=persona1)
        Boleta.objects.filter(numero=4).update(estado='comprada', persona=persona2)
        response = self.client.get(url, follow=True)
        self.assertContains(response, 'nombre o contacto aparece con datos diferentes')

    def test_api_acepta_dominio_publico_validado_por_proxy(self):
        from django.test import override_settings
        with override_settings(DEBUG=False, ALLOWED_HOSTS=['rifa.example'], USE_X_FORWARDED_HOST=True, SECURE_SSL_REDIRECT=True, SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https')):
            response = self.client.get('/api/boletas/', HTTP_HOST='backend:8000', HTTP_X_FORWARDED_HOST='rifa.example', HTTP_X_FORWARDED_PROTO='https')
            self.assertEqual(response.status_code, 200)
            response = self.client.get('/api/boletas/', HTTP_HOST='backend:8000', HTTP_X_FORWARDED_HOST='otro.example', HTTP_X_FORWARDED_PROTO='https')
            self.assertEqual(response.status_code, 400)


class ProteccionesTest(TestCase):
    def test_solicitud_exige_csrf_y_acepta_token_valido(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        datos = {'nombre': 'Ana', 'contacto': '@ana', 'boletas': json.dumps(['001'])}
        self.assertEqual(client.post(reverse('crear_solicitud'), datos).status_code, 403)
        client.get(reverse('csrf'))
        token = client.cookies['csrftoken'].value
        Boleta.objects.get_or_create(numero=1)
        self.assertEqual(client.post(reverse('crear_solicitud'), datos, HTTP_X_CSRFTOKEN=token).status_code, 201)

    def test_limite_de_intentos_compartido(self):
        from .models import LimiteIntentos
        for _ in range(10):
            self.assertNotEqual(self.client.post(reverse('crear_solicitud'), {}).status_code, 429)
        response = self.client.post(reverse('crear_solicitud'), {})
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response)
        self.assertEqual(LimiteIntentos.objects.get(categoria='solicitud').cantidad, 10)
        self.assertEqual(self.client.post(reverse('admin:login'), {}).status_code, 200)

    def test_intentos_admin_limitados(self):
        for _ in range(10):
            self.assertEqual(self.client.post(reverse('admin:login'), {}).status_code, 200)
        self.assertEqual(self.client.post(reverse('admin:login'), {}).status_code, 429)

    def test_admin_rechaza_archivo_disfrazado(self):
        from .admin import ComprobanteForm
        archivo = SimpleUploadedFile('falso.pdf', b'no es un pdf', content_type='application/pdf')
        form = ComprobanteForm(files={'archivo': archivo})
        self.assertFalse(form.is_valid())
        self.assertIn('archivo', form.errors)


class ComprobantesAdminTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('admin-prueba', 'admin@example.com', 'clave-segura-123')
        self.client.force_login(self.user)

    def test_indica_si_el_comprobante_llego_con_solicitud_o_esta_en_ficha(self):
        from .models import Solicitud
        con = Persona.objects.create(nombre='Con archivo', contacto='111')
        manual = Persona.objects.create(nombre='Archivo en ficha', contacto='222')
        sin = Persona.objects.create(nombre='Sin archivo', contacto='333')
        archivo_con = Comprobante.objects.create(persona=con, archivo=SimpleUploadedFile('pago.pdf', b'%PDF-1.4 ejemplo'))
        archivo_manual = Comprobante.objects.create(persona=manual, archivo=SimpleUploadedFile('pago.pdf', b'%PDF-1.4 ejemplo'))
        self.addCleanup(archivo_con.archivo.delete, False)
        self.addCleanup(archivo_manual.archivo.delete, False)
        Solicitud.objects.create(persona=con, comprobante=archivo_con, numeros=['001'])
        solicitud_manual = Solicitud.objects.create(persona=manual, numeros=['002'])
        Solicitud.objects.create(persona=sin, numeros=['003'])
        url = reverse('admin:boletas_solicitud_changelist')
        respuesta = self.client.get(url)
        self.assertContains(respuesta, 'Enviado con solicitud')
        self.assertContains(respuesta, 'Archivo en ficha de persona')
        filas = {s.persona.nombre: s for s in respuesta.context['cl'].result_list}
        self.assertTrue(filas['Con archivo'].comprobante_id)
        self.assertTrue(filas['Archivo en ficha'].persona_tiene_comprobante)
        self.assertFalse(filas['Archivo en ficha'].comprobante_id)
        self.assertFalse(filas['Sin archivo'].persona_tiene_comprobante)
        detalle = self.client.get(reverse('admin:boletas_solicitud_change', args=[solicitud_manual.pk]))
        self.assertContains(detalle, 'Ver comprobante 1')
        filtrada = self.client.get(url, {'comprobante_enviado': 'si'})
        self.assertEqual([s.persona.nombre for s in filtrada.context['cl'].result_list], ['Con archivo'])

    def test_adjuntar_comprobante_desde_solicitud_sin_marcar_como_enviado_por_cliente(self):
        from .models import Solicitud
        persona = Persona.objects.create(nombre='Cliente', contacto='12345')
        solicitud = Solicitud.objects.create(persona=persona, numeros=['001'])
        url = reverse('admin:boletas_solicitud_change', args=[solicitud.pk])
        archivo = SimpleUploadedFile('pago.pdf', b'%PDF-1.4 ejemplo', content_type='application/pdf')
        respuesta = self.client.post(url, {'nuevo_comprobante': archivo, '_save': 'Guardar'})
        self.assertEqual(respuesta.status_code, 302)
        comprobante = persona.comprobantes.get()
        self.addCleanup(comprobante.archivo.delete, False)
        solicitud.refresh_from_db()
        self.assertIsNone(solicitud.comprobante_id)
        self.assertContains(self.client.get(url), reverse('comprobante', args=[comprobante.pk]))
        respuesta = self.client.get(reverse('comprobante', args=[comprobante.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['Content-Type'], 'application/pdf')
        respuesta.close()

    def test_rechaza_comprobante_invalido_desde_solicitud(self):
        from .models import Solicitud
        persona = Persona.objects.create(nombre='Cliente', contacto='12345')
        solicitud = Solicitud.objects.create(persona=persona, numeros=['001'])
        archivo = SimpleUploadedFile('falso.pdf', b'no es pdf', content_type='application/pdf')
        respuesta = self.client.post(reverse('admin:boletas_solicitud_change', args=[solicitud.pk]), {'nuevo_comprobante': archivo, '_save': 'Guardar'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(persona.comprobantes.exists())


class NotificacionesTests(TestCase):
    def test_aviso_se_publica_solo_despues_de_confirmar(self):
        from unittest.mock import patch
        from .notificaciones import notificar_boletas
        with patch('boletas.notificaciones.async_to_sync') as enviar:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                notificar_boletas()
                self.assertEqual(enviar.call_count, 0)
            self.assertEqual(len(callbacks), 1)
            enviar.return_value.assert_called_once_with('boletas', {'type': 'boletas.actualizadas'})

    def test_no_se_publica_aviso_si_la_transaccion_se_revierte(self):
        from django.db import transaction
        from .notificaciones import notificar_boletas
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            try:
                with transaction.atomic():
                    notificar_boletas()
                    raise ValueError('cancelar')
            except ValueError:
                pass
        self.assertEqual(callbacks, [])

    def test_admin_al_aprobar_programa_actualizacion(self):
        from unittest.mock import patch
        from .models import Solicitud
        admin = get_user_model().objects.create_superuser('admin-live', 'admin@example.com', 'clave-segura-123')
        self.client.force_login(admin)
        respuesta = self.client.post(reverse('crear_solicitud'), {'nombre': 'Ana', 'contacto': '123', 'boletas': '["004"]'})
        solicitud = Solicitud.objects.get(pk=respuesta.json()['id'])
        with patch('boletas.admin.notificar_boletas') as notificar:
            self.client.post(reverse('admin:boletas_solicitud_changelist'), {'action': 'aprobar', '_selected_action': [solicitud.pk]})
            notificar.assert_called_once()
            self.assertEqual(Boleta.objects.get(numero=4).estado, 'comprada')

    def test_reserva_exitosa_programa_aviso_pero_conflicto_no(self):
        from unittest.mock import patch
        with patch('boletas.views.notificar_boletas') as notificar:
            respuesta = self.client.post(reverse('crear_solicitud'), {'nombre': 'Ana', 'contacto': '123', 'boletas': '["001"]'})
            self.assertEqual(respuesta.status_code, 201)
            notificar.assert_called_once()
            notificar.reset_mock()
            respuesta = self.client.post(reverse('crear_solicitud'), {'nombre': 'Ana', 'contacto': '123', 'boletas': '["001"]'})
            self.assertEqual(respuesta.status_code, 409)
            notificar.assert_not_called()

    def test_websocket_publica_solo_evento_y_rechaza_origen_ajeno(self):
        import asyncio
        from asgiref.testing import ApplicationCommunicator
        from channels.layers import get_channel_layer
        from django.test import override_settings
        from channels.routing import URLRouter
        from channels.security.websocket import AllowedHostsOriginValidator
        from django.urls import path
        from .consumers import BoletasConsumer

        async def comprobar():
            application = AllowedHostsOriginValidator(URLRouter([path('ws/boletas/', BoletasConsumer.as_asgi())]))
            def conexion(origen):
                return ApplicationCommunicator(application, {
                    'type': 'websocket', 'asgi': {'version': '3.0'},
                    'path': '/ws/boletas/', 'query_string': b'',
                    'headers': [(b'host', b'rifa.example'), (b'origin', origen)],
                    'client': ('127.0.0.1', 12345), 'server': ('rifa.example', 443),
                    'scheme': 'wss', 'subprotocols': [],
                })
            mala = conexion(b'https://otro.example')
            await mala.send_input({'type': 'websocket.connect'})
            self.assertEqual((await mala.receive_output())['type'], 'websocket.close')
            await mala.wait()
            buena = conexion(b'https://rifa.example')
            await buena.send_input({'type': 'websocket.connect'})
            self.assertEqual((await buena.receive_output())['type'], 'websocket.accept')
            await get_channel_layer().group_send('boletas', {'type': 'boletas.actualizadas'})
            evento = await buena.receive_output()
            self.assertEqual(json.loads(evento['text']), {'tipo': 'boletas_actualizadas'})
            await buena.send_input({'type': 'websocket.receive', 'text': '{}'})
            self.assertEqual(await buena.receive_output(), {'type': 'websocket.close', 'code': 1008})
            await buena.send_input({'type': 'websocket.disconnect', 'code': 1008})
            await buena.wait()

        with override_settings(DEBUG=False, ALLOWED_HOSTS=['rifa.example'], CHANNEL_LAYERS={
            'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'},
        }):
            asyncio.run(comprobar())
