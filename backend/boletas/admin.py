from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils.html import format_html
from unfold.admin import ModelAdmin, TabularInline
from .models import Boleta, Comprobante, Persona, Solicitud
from .importacion import importar_compras
from .exportacion import exportar_compras
from .notificaciones import notificar_boletas
from .views import validar_firma_comprobante


class ImportacionExcelForm(forms.Form):
    archivo = forms.FileField(label='Archivo Excel (.xlsx)', widget=forms.FileInput(attrs={'accept': '.xlsx'}))


class PersonaForm(forms.ModelForm):
    boletas = forms.ModelMultipleChoiceField(
        label='Boletas', queryset=Boleta.objects.none(), required=False,
        widget=FilteredSelectMultiple('boletas', is_stacked=False),
        help_text='Selecciona los números comprados. Las boletas ya asignadas a otra persona no aparecen.',
    )

    class Meta:
        model = Persona
        fields = ('nombre', 'contacto', 'boletas')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        disponibles = Q(estado=Boleta.Estado.DISPONIBLE, persona__isnull=True)
        if self.instance.pk:
            disponibles |= Q(persona=self.instance)
            self.initial['boletas'] = self.instance.boletas.exclude(solicitud__estado=Solicitud.Estado.PENDIENTE).values_list('pk', flat=True)
        disponibles &= ~Q(solicitud__estado=Solicitud.Estado.PENDIENTE)
        if self.is_bound:
            # Conserva los números enviados aunque hayan dejado de estar disponibles.
            enviados = [valor for valor in self.data.getlist(self.add_prefix('boletas')) if valor.isdigit()]
            disponibles |= Q(pk__in=enviados)
        self.fields['boletas'].queryset = Boleta.objects.filter(disponibles).order_by('numero')

    def clean_boletas(self):
        boletas = self.cleaned_data['boletas']
        ids = list(boletas.values_list('pk', flat=True))
        libres = Q(estado=Boleta.Estado.DISPONIBLE, persona__isnull=True)
        if self.instance.pk:
            libres |= Q(persona=self.instance)
        ocupadas = Boleta.objects.filter(pk__in=ids).exclude(libres).order_by('numero')
        ocupadas = ocupadas | Boleta.objects.filter(pk__in=ids, solicitud__estado=Solicitud.Estado.PENDIENTE)
        numeros = sorted({f'{boleta.numero:03d}' for boleta in ocupadas})
        numeros = sorted(set(numeros) | set(getattr(self, 'conflictos_guardado', [])))
        if numeros:
            raise forms.ValidationError('Las boletas %(numeros)s ya no están disponibles. Retíralas de la selección y elige otras.', params={'numeros': ', '.join(numeros)})
        return boletas


class ComprobanteForm(forms.ModelForm):
    def clean_archivo(self):
        archivo = self.cleaned_data.get('archivo')
        if archivo and hasattr(archivo, 'content_type'):
            validar_firma_comprobante(archivo)
        return archivo

    class Meta:
        model = Comprobante
        fields = ('archivo',)
        widgets = {'archivo': forms.FileInput(attrs={'accept': '.jpg,.jpeg,.png,.pdf'})}


class ComprobanteInline(TabularInline):
    form = ComprobanteForm
    model = Comprobante
    extra = 1
    readonly_fields = ('descargar',)
    fields = ('archivo', 'descargar')
    can_delete = False
    verbose_name_plural = 'Comprobantes (si hay errores, vuelve a seleccionar el archivo)'

    @admin.display(description='Archivo actual')
    def descargar(self, obj):
        if obj.pk and obj.archivo:
            return format_html('<a href="{}">Descargar comprobante</a>', reverse('comprobante', args=[obj.pk]))
        return 'Sin comprobante'


class BoletasOcupadas(Exception):
    def __init__(self, numeros):
        self.numeros = numeros


class CategoriaPremioFilter(admin.SimpleListFilter):
    title = 'categoría de premio'
    parameter_name = 'categoria_premio'

    def lookups(self, request, model_admin):
        return [('sin_compra', 'Sin compra aprobada'), ('principal', 'Premio principal'), ('tres', 'Tres premios')]

    def queryset(self, request, queryset):
        if self.value() == 'sin_compra':
            return queryset.filter(total_compradas=0)
        if self.value() == 'principal':
            return queryset.filter(total_compradas__gte=1, total_compradas__lt=3)
        if self.value() == 'tres':
            return queryset.filter(total_compradas__gte=3)
        return queryset


@admin.register(Persona)
class PersonaAdmin(ModelAdmin):
    form = PersonaForm
    change_list_template = 'admin/boletas/persona/change_list.html'
    list_display = ('nombre', 'contacto', 'numeros', 'compradas', 'categoria')
    list_filter = (CategoriaPremioFilter,)
    readonly_fields = ('compradas', 'categoria')
    search_fields = ('nombre', 'contacto')
    inlines = [ComprobanteInline]
    save_as = False

    class Media:
        js = ('boletas/aleatorias.js',)

    def get_urls(self):
        return [
            path('importar-excel/', self.admin_site.admin_view(self.importar_excel), name='boletas_persona_importar'),
            path('exportar-excel/', self.admin_site.admin_view(self.exportar_excel), name='boletas_persona_exportar'),
        ] + super().get_urls()

    def exportar_excel(self, request):
        if not self.has_view_permission(request) or not self.admin_site._registry[Boleta].has_view_permission(request):
            raise PermissionDenied
        try:
            datos = exportar_compras()
        except ValidationError as exc:
            self.message_user(request, f'No se pudo exportar un archivo compatible: {" ".join(exc.messages)}', messages.ERROR)
            return redirect('admin:boletas_persona_changelist')
        response = HttpResponse(datos, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="compras-rifa.xlsx"'
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response

    def importar_excel(self, request):
        if not self.has_add_permission(request) or not self.has_change_permission(request):
            raise PermissionDenied
        form = ImportacionExcelForm(request.POST or None, request.FILES or None)
        if request.method == 'POST' and form.is_valid():
            try:
                personas, boletas = importar_compras(form.cleaned_data['archivo'])
            except ValidationError as exc:
                form.add_error('archivo', exc)
            else:
                self.message_user(request, f'Importación completada: {personas} personas y {boletas} boletas.', messages.SUCCESS)
                return redirect('admin:boletas_persona_changelist')
        context = {**self.admin_site.each_context(request), 'title': 'Importar compras desde Excel', 'opts': self.model._meta, 'form': form}
        return TemplateResponse(request, 'admin/boletas/persona/importar.html', context)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            total_compradas=Count('boletas', filter=Q(boletas__estado=Boleta.Estado.COMPRADA))
        ).prefetch_related('boletas')

    @admin.display(description='Boletas compradas', ordering='total_compradas')
    def compradas(self, obj):
        return obj.cantidad_comprada

    @admin.display(description='Participa por')
    def categoria(self, obj):
        return obj.categoria_premio

    def get_form(self, request, obj=None, change=False, **kwargs):
        base = super().get_form(request, obj, change=change, **kwargs)
        conflictos = getattr(request, '_conflictos_boletas', [])
        if not conflictos:
            return base

        class FormularioConConflictos(base):
            conflictos_guardado = conflictos

        return FormularioConConflictos

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except BoletasOcupadas as exc:
            request._conflictos_boletas = exc.numeros
            for archivo in request.FILES.values():
                archivo.seek(0)
            return super().changeform_view(request, object_id, form_url, extra_context)

    @admin.display(description='Boletas')
    def numeros(self, obj):
        return ', '.join(str(boleta) for boleta in obj.boletas.all()) or '—'

    def save_related(self, request, form, formsets, change):
        persona = form.instance
        selected = list(form.cleaned_data['boletas'].values_list('pk', flat=True))
        liberadas = Boleta.objects.filter(persona=persona).exclude(solicitud__estado=Solicitud.Estado.PENDIENTE).exclude(pk__in=selected).update(persona=None, solicitud=None, estado=Boleta.Estado.DISPONIBLE)
        asignadas = Boleta.objects.filter(pk__in=selected, persona__isnull=True, estado=Boleta.Estado.DISPONIBLE).update(persona=persona, estado=Boleta.Estado.COMPRADA)
        # El formulario solo ofrece boletas libres o ya asignadas a esta persona.
        # La transacción del administrador revierte la operación si una cambió entretanto.
        if Boleta.objects.filter(pk__in=selected, persona=persona).count() != len(selected):
            ocupadas = Boleta.objects.filter(pk__in=selected).exclude(persona=persona).order_by('numero')
            raise BoletasOcupadas([f'{boleta.numero:03d}' for boleta in ocupadas])
        super().save_related(request, form, formsets, change)
        if liberadas or asignadas:
            notificar_boletas()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Boleta)
class BoletaAdmin(ModelAdmin):
    list_display = ('numero_formato', 'estado', 'persona', 'actualizada')
    list_filter = ('estado',)
    search_fields = ('numero', 'persona__nombre', 'persona__contacto')
    readonly_fields = ('numero_formato', 'actualizada')
    fields = ('numero_formato', 'estado', 'persona', 'actualizada')
    list_per_page = 100

    @admin.display(description='Número', ordering='numero')
    def numero_formato(self, obj):
        return f'{obj.numero:03d}'

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.solicitud_id and obj.solicitud.estado == Solicitud.Estado.PENDIENTE:
            return ('numero_formato', 'estado', 'persona', 'actualizada')
        return self.readonly_fields

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if any(field in form.changed_data for field in ('estado', 'persona')):
            notificar_boletas()

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ComprobanteSolicitudFilter(admin.SimpleListFilter):
    title = 'comprobante en solicitud'
    parameter_name = 'comprobante_enviado'

    def lookups(self, request, model_admin):
        return [('si', 'Enviado con la solicitud'), ('no', 'No enviado con la solicitud')]

    def queryset(self, request, queryset):
        if self.value() == 'si':
            return queryset.filter(comprobante__isnull=False)
        if self.value() == 'no':
            return queryset.filter(comprobante__isnull=True)
        return queryset


class SolicitudAdminForm(forms.ModelForm):
    nuevo_comprobante = forms.FileField(
        label='Añadir comprobante', required=False,
        help_text='PDF, JPG o PNG de hasta 5 MB. Se guarda en la ficha de la persona.',
        validators=Comprobante._meta.get_field('archivo').validators,
        widget=forms.FileInput(attrs={'accept': '.jpg,.jpeg,.png,.pdf'}),
    )

    class Meta:
        model = Solicitud
        fields = ()

    def clean_nuevo_comprobante(self):
        archivo = self.cleaned_data.get('nuevo_comprobante')
        if archivo:
            validar_firma_comprobante(archivo)
        return archivo


@admin.register(Solicitud)
class SolicitudAdmin(ModelAdmin):
    form = SolicitudAdminForm
    list_display = ('id', 'persona', 'numeros_display', 'estado', 'comprobante_enviado', 'comprobante_en_persona', 'creada')
    list_filter = ('estado', ComprobanteSolicitudFilter)
    search_fields = ('persona__nombre', 'persona__contacto')
    readonly_fields = ('persona_enlace', 'numeros_display', 'estado', 'creada', 'comprobante_enlace')
    fields = (*readonly_fields, 'nuevo_comprobante')
    actions = ('aprobar', 'rechazar')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('persona', 'comprobante').annotate(
            persona_tiene_comprobante=Exists(Comprobante.objects.filter(persona_id=OuterRef('persona_id')))
        )

    @admin.display(description='Enviado con solicitud', boolean=True)
    def comprobante_enviado(self, obj):
        return bool(obj.comprobante_id)

    @admin.display(description='Archivo en ficha de persona', boolean=True)
    def comprobante_en_persona(self, obj):
        return obj.persona_tiene_comprobante

    @admin.display(description='Boletas')
    def numeros_display(self, obj):
        return ', '.join(obj.numeros)

    @admin.display(description='Persona y comprobantes')
    def persona_enlace(self, obj):
        return format_html('<a href="{}">{}</a>', reverse('admin:boletas_persona_change', args=[obj.persona_id]), obj.persona)

    @admin.display(description='Comprobante enviado')
    def comprobante_enlace(self, obj):
        from django.utils.html import format_html_join
        archivos = obj.persona.comprobantes.all()
        if archivos:
            return format_html_join('<br>', '<a href="{}" target="_blank" rel="noopener">Ver comprobante {}</a>',
                                    ((reverse('comprobante', args=[archivo.pk]), indice) for indice, archivo in enumerate(archivos, 1)))
        return 'No enviado; puedes añadirlo en la ficha de la persona.'

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if not request.user.has_perm('boletas.add_comprobante'):
            form.base_fields['nuevo_comprobante'].disabled = True
        return form

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        archivo = form.cleaned_data.get('nuevo_comprobante')
        if archivo:
            if not request.user.has_perm('boletas.add_comprobante'):
                raise PermissionDenied
            Comprobante.objects.create(persona=obj.persona, archivo=archivo)

    @admin.action(description='Aprobar solicitudes seleccionadas')
    def aprobar(self, request, queryset):
        self._resolver(request, queryset, aprobar=True)

    @admin.action(description='Rechazar solicitudes seleccionadas y liberar boletas')
    def rechazar(self, request, queryset):
        self._resolver(request, queryset, aprobar=False)

    def _resolver(self, request, queryset, aprobar):
        count = 0
        with transaction.atomic():
            for solicitud in queryset.select_for_update().filter(estado=Solicitud.Estado.PENDIENTE):
                boletas = Boleta.objects.filter(solicitud=solicitud, estado=Boleta.Estado.RESERVADA)
                if boletas.count() != len(solicitud.numeros):
                    self.message_user(request, f'La solicitud {solicitud.pk} tiene boletas inconsistentes; no se modificó.', messages.ERROR)
                    continue
                if aprobar:
                    boletas.update(estado=Boleta.Estado.COMPRADA)
                    solicitud.estado = Solicitud.Estado.APROBADA
                else:
                    boletas.update(estado=Boleta.Estado.DISPONIBLE, persona=None, solicitud=None)
                    solicitud.estado = Solicitud.Estado.RECHAZADA
                solicitud.save(update_fields=['estado'])
                count += 1
            if count:
                notificar_boletas()
        self.message_user(request, f'Solicitudes procesadas: {count}.', messages.SUCCESS)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
