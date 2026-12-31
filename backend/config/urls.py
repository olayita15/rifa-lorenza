from django.contrib import admin
from django.urls import path
from boletas import views

admin.site.site_header = 'Administración de Rifa Lorencita'
admin.site.site_title = 'Rifa Lorencita'
admin.site.index_title = 'Administrar boletas'
urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/csrf/', views.csrf, name='csrf'),
    path('api/boletas/', views.lista_boletas, name='lista_boletas'),
    path('api/aleatorias/', views.boletas_aleatorias, name='boletas_aleatorias'),
    path('api/administrador/', views.estado_administrador, name='estado_administrador'),
    path('api/solicitudes/', views.crear_solicitud, name='crear_solicitud'),
    path('comprobantes/<int:pk>/', admin.site.admin_view(views.comprobante), name='comprobante'),
]
