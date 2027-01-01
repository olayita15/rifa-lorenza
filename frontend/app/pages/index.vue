<script setup lang="ts">
import fotoLorencita from '~/assets/images/lorencita-y-su-humano.png'
type Boleta = { numero: string; estado: 'disponible' | 'reservada' | 'comprada' }
type Respuesta = { id: number; boletas: string[] }
const config = useRuntimeConfig()
const { data, status, refresh } = await useFetch<{ boletas: Boleta[] }>('/api/boletas/', { server: false })
const { data: administrador } = await useFetch<{ puede_elegir_aleatorias: boolean }>('/api/administrador/', { server: false, default: () => ({ puede_elegir_aleatorias: false }) })
const cantidadAleatoria = ref(1)
const eligiendo = ref(false)
const errorAleatorio = ref('')
const animadas = ref<string[]>([])
const busqueda = ref('')
const seleccion = ref<string[]>([])
const modal = ref<HTMLDialogElement | null>(null)
const nombre = ref('')
const contacto = ref('')
const archivo = ref<File | null>(null)
const enviando = ref(false)
const error = ref('')
const noDisponibles = ref<string[]>([])
const solicitud = ref<Respuesta | null>(null)
const disponibles = computed(() => (data.value?.boletas ?? []).filter(b => b.estado === 'disponible'))
const porcentajeVendido = computed(() => {
  const boletas = data.value?.boletas ?? []
  if (!boletas.length) return 0
  return Math.round(boletas.filter(b => b.estado === 'comprada').length / boletas.length * 1000) / 10
})
const visibles = computed(() => (data.value?.boletas ?? []).filter(b => b.numero.includes(busqueda.value.trim())))
const estados: Record<Boleta['estado'], string> = { disponible: 'Disponible', reservada: 'Reservada', comprada: 'Vendida' }
const seleccionOrdenada = computed(() => [...seleccion.value].sort())
const enlaceWhatsapp = computed(() => {
  if (!solicitud.value) return ''
  const mensaje = `Hola, soy ${nombre.value}. Solicité las boletas ${solicitud.value.boletas.join(', ')} para la Rifa Lorencita. Mi contacto es ${contacto.value}. Solicitud #${solicitud.value.id}.`
  return `https://wa.me/${config.public.whatsappNumber}?text=${encodeURIComponent(mensaje)}`
})
function alternar(numero: string) {
  noDisponibles.value = noDisponibles.value.filter(n => n !== numero)
  seleccion.value = seleccion.value.includes(numero) ? seleccion.value.filter(n => n !== numero) : [...seleccion.value, numero]
}
async function elegirAleatorias() {
  if (eligiendo.value) return
  const cantidad = Number(cantidadAleatoria.value)
  if (!Number.isInteger(cantidad) || cantidad < 1 || cantidad > 1000) {
    errorAleatorio.value = 'Indica una cantidad entre 1 y 1000.'
    return
  }
  eligiendo.value = true
  errorAleatorio.value = ''
  try {
    const params = new URLSearchParams({ cantidad: String(cantidad) })
    for (const numero of seleccion.value) params.append('excluir', numero)
    const resultado = await $fetch<{ boletas: string[] }>(`/api/aleatorias/?${params}`)
    await refresh()
    const libres = new Set(disponibles.value.map(b => b.numero))
    if (resultado.boletas.some(n => !libres.has(n))) {
      errorAleatorio.value = 'La disponibilidad cambió. Intenta de nuevo.'
      return
    }
    seleccion.value = [...seleccion.value, ...resultado.boletas]
    busqueda.value = ''
    animadas.value = resultado.boletas
    window.setTimeout(() => { animadas.value = [] }, 900)
  } catch (e: unknown) {
    const fallo = e as { data?: { error?: string } }
    errorAleatorio.value = fallo.data?.error || 'No se pudieron elegir los números. Inténtalo de nuevo.'
  } finally {
    eligiendo.value = false
  }
}
function abrir() { solicitud.value = null; modal.value?.showModal() }
function quitarNoDisponibles() {
  seleccion.value = seleccion.value.filter(n => !noDisponibles.value.includes(n))
  noDisponibles.value = []
  error.value = ''
}
function cerrar() { modal.value?.close() }
async function enviar() {
  if (enviando.value) return
  error.value = ''
  noDisponibles.value = []
  const body = new FormData()
  body.set('nombre', nombre.value.trim())
  body.set('contacto', contacto.value.trim())
  body.set('boletas', JSON.stringify(seleccionOrdenada.value))
  if (archivo.value) body.set('comprobante', archivo.value)
  enviando.value = true
  try {
    await $fetch('/api/csrf/')
    const token = document.cookie.split('; ').find(c => c.startsWith('csrftoken='))?.split('=')[1]
    if (!token) throw new Error('No se pudo iniciar la protección del formulario.')
    solicitud.value = await $fetch<Respuesta>('/api/solicitudes/', { method: 'POST', body, headers: { 'X-CSRFToken': token } })
    seleccion.value = []
    noDisponibles.value = []
    error.value = ''
    await refresh()
  } catch (e: unknown) {
    const fallo = e as { data?: { error?: string; no_disponibles?: string[] } }
    error.value = fallo.data?.error || 'No pudimos guardar tu solicitud. Inténtalo de nuevo.'
    noDisponibles.value = fallo.data?.no_disponibles ?? []
    if (noDisponibles.value.length) await refresh()
  } finally { enviando.value = false }
}
// El WebSocket solo avisa de cambios; la API sigue siendo la fuente de verdad.
let socket: WebSocket | undefined
let reconexion: ReturnType<typeof setTimeout> | undefined
let consultaPeriodica: ReturnType<typeof setInterval> | undefined
let esperando = 1000
let desmontado = false
let actualizando = false
let consultaPendiente = false

async function actualizarDisponibilidad() {
  if (actualizando) { consultaPendiente = true; return }
  actualizando = true
  try {
    do {
      consultaPendiente = false
      await refresh()
      if (status.value !== 'success' || !data.value) continue
      const libres = new Set(data.value.boletas.filter(b => b.estado === 'disponible').map(b => b.numero))
      const ocupadas = seleccion.value.filter(numero => !libres.has(numero))
      if (ocupadas.length) {
        noDisponibles.value = ocupadas
        error.value = 'Algunas boletas ya no están disponibles.'
      } else if (noDisponibles.value.length) {
        noDisponibles.value = []
        error.value = ''
      }
    } while (consultaPendiente && !desmontado)
  } finally { actualizando = false }
}

function conectarDisponibilidad() {
  if (desmontado) return
  const protocolo = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const url = config.public.websocketUrl || `${protocolo}//${window.location.host}/ws/boletas/`
  socket = new WebSocket(url)
  socket.onopen = () => { esperando = 1000; void actualizarDisponibilidad() }
  socket.onmessage = (evento) => {
    try {
      if (JSON.parse(evento.data)?.tipo === 'boletas_actualizadas') void actualizarDisponibilidad()
    } catch { /* Ignorar mensajes que no corresponden a la aplicación. */ }
  }
  socket.onerror = () => socket?.close()
  socket.onclose = () => {
    if (desmontado) return
    reconexion = setTimeout(conectarDisponibilidad, esperando)
    esperando = Math.min(esperando * 2, 30000)
  }
}

onMounted(() => {
  conectarDisponibilidad()
  // Recupera cambios perdidos o mantiene la página útil si Redis no está disponible.
  consultaPeriodica = setInterval(() => void actualizarDisponibilidad(), 30000)
})
onBeforeUnmount(() => {
  desmontado = true
  if (reconexion) clearTimeout(reconexion)
  if (consultaPeriodica) clearInterval(consultaPeriodica)
  socket?.close()
})
</script>

<template>
  <main class="min-h-screen bg-[#f9f7f2] text-[#292b26] pb-36">
    <div class="mx-auto max-w-5xl px-5 sm:px-8">
      <header class="flex items-center justify-between py-6 sm:py-8">
        <a href="/" class="flex items-center gap-2.5 font-extrabold tracking-tight"><span class="grid size-10 place-items-center rounded-2xl bg-[#e3eadc] text-xl" aria-hidden="true">🐾</span><span>Rifa Lorencita</span></a>
        <span class="rounded-full bg-white px-3 py-1.5 text-xs font-semibold text-[#697765] shadow-sm">Para Lorencita ♥</span>
      </header>
      <section class="mt-5 sm:mt-10" aria-label="Rifa para Lorencita">
        <div class="flex items-center justify-between gap-2 sm:gap-8">
          <div class="min-w-0 flex-1 py-3">
            <p class="mb-3 text-[10px] font-bold uppercase tracking-[.16em] text-[#899b7d] sm:text-xs sm:tracking-[.2em]">Una patita a la vez</p>
            <h1 class="text-3xl font-extrabold leading-[1.05] tracking-tight sm:text-6xl">Elige tu <span class="text-[#78936c]">número.</span></h1>
            <p class="mt-3 text-sm text-[#7c8178]">Tu suerte también ayuda 🐶</p>
            <div class="mt-4 flex items-center gap-2 text-xs font-medium text-[#7c8178]"><span class="size-2 rounded-full bg-[#87aa76]" /> {{ disponibles.length }} disponibles</div>
          </div>
          <div class="relative h-44 w-[43%] max-w-44 shrink-0 overflow-hidden rounded-[2rem] bg-[#e8efe3] sm:h-72 sm:w-72 sm:max-w-none sm:rounded-[3rem]">
            <img :src="fotoLorencita" alt="Lorencita en brazos de su compañero" class="h-full w-full object-contain object-bottom" fetchpriority="high" />
          </div>
        </div>
      </section>
      <div v-if="solicitud" class="mt-7 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-[#eaf2e5] p-4 text-sm text-[#536e49]" role="status"><span>Solicitud #{{ solicitud.id }} · Pendiente</span><a :href="enlaceWhatsapp" target="_blank" rel="noopener noreferrer" class="font-bold underline">Enviar por WhatsApp ↗</a></div>
      <section class="mt-8 sm:mt-10" aria-label="Boletas de la rifa">
        <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:gap-5">
        <label class="input flex h-14 w-full min-w-0 flex-1 items-center gap-3 rounded-2xl border border-[#e8e8df] bg-white px-4 shadow-sm focus-within:outline-[#8ba47d]">
          <span class="text-lg text-[#899489]" aria-hidden="true">⌕</span>
          <span class="sr-only">Buscar número</span>
          <input v-model="busqueda" type="search" inputmode="numeric" maxlength="3" placeholder="Busca tu número favorito" class="grow text-sm" />
          <span class="hidden text-xs text-[#a9aea4] sm:inline">000 — 999</span>
        </label>
        <div v-if="data?.boletas.length && status !== 'error'" class="w-full rounded-2xl border border-[#eeeee7] bg-white px-4 py-3 shadow-sm sm:w-56 sm:shrink-0">
          <div class="flex items-center justify-between gap-3 text-xs font-semibold"><span class="text-[#7c8178]">Boletas vendidas</span><span class="tabular-nums text-[#617f58]">{{ porcentajeVendido.toLocaleString('es-CO') }} %</span></div>
          <progress class="progress mt-2 block h-2 w-full bg-[#edf1ea] text-[#78966e]" :value="porcentajeVendido" max="100" :aria-label="`Boletas vendidas: ${porcentajeVendido.toLocaleString('es-CO')} por ciento`" />
        </div>
        </div>
        <div v-if="administrador?.puede_elegir_aleatorias" class="mt-5 rounded-2xl border border-[#e2eadd] bg-[#f2f7ef] p-4 sm:flex sm:items-end sm:justify-between sm:gap-4">
          <div><p class="text-sm font-bold text-[#526d49]">🐾 Elegir al azar</p><p class="mt-1 text-xs text-[#7c8d76]">Herramienta de administración</p></div>
          <div class="mt-3 flex gap-2 sm:mt-0"><label class="sr-only" for="cantidad-aleatoria">Cantidad de números</label><input id="cantidad-aleatoria" v-model.number="cantidadAleatoria" type="number" min="1" max="1000" class="input input-sm w-20 rounded-xl border-[#dce7d7] bg-white" /><button type="button" class="btn btn-sm rounded-xl border-0 bg-[#73916a] text-white hover:bg-[#607f58]" :disabled="eligiendo || status !== 'success'" @click="elegirAleatorias">{{ eligiendo ? 'Eligiendo…' : 'Elegir números' }}</button></div>
          <p v-if="errorAleatorio" class="mt-2 text-xs text-error" role="alert">{{ errorAleatorio }}</p>
        </div>
        <div class="mb-3 mt-8 flex items-center justify-between"><h2 class="text-sm font-bold">Números de la rifa</h2><span class="text-xs text-[#9a9f96]">{{ visibles.length }} números</span></div>
        <div class="mb-4 flex flex-wrap gap-x-4 gap-y-2 text-xs text-[#697166]" aria-label="Estados de las boletas">
          <span class="flex items-center gap-1.5"><span class="size-3 rounded border border-[#dce3d8] bg-white" aria-hidden="true" /> Disponible</span>
          <span class="flex items-center gap-1.5"><span class="size-3 rounded bg-[#f4ddb4]" aria-hidden="true" /> Reservada</span>
          <span class="flex items-center gap-1.5"><span class="size-3 rounded bg-[#e5cece]" aria-hidden="true" /> Vendida</span>
          <span class="flex items-center gap-1.5"><span class="size-3 rounded bg-[#78966e]" aria-hidden="true" /> Elegida</span>
        </div>
        <div v-if="(status === 'pending' || status === 'idle') && !data?.boletas.length" class="py-16 text-center text-sm text-[#8a9286]" role="status">Cargando números...</div>
        <div v-else-if="status === 'error'" class="alert alert-error text-sm" role="alert">No pudimos cargar las boletas. <button class="underline" @click="refresh()">Reintentar</button></div>
        <div v-else-if="!visibles.length" class="rounded-2xl bg-white py-14 text-center text-sm text-[#8a9286]">No encontramos ese número.</div>
        <div v-else class="grid grid-cols-5 gap-2 sm:grid-cols-8 md:grid-cols-10">
          <button v-for="boleta in visibles" :key="boleta.numero" type="button" class="aspect-square rounded-xl border text-sm font-bold tabular-nums transition sm:text-base" :class="[boleta.estado === 'comprada' ? 'cursor-not-allowed border-[#e1c5c5] bg-[#f2e0e0] text-[#805757]' : boleta.estado === 'reservada' ? 'cursor-not-allowed border-[#ead4ad] bg-[#fbefd9] text-[#80683c]' : seleccion.includes(boleta.numero) ? 'border-[#77976c] bg-[#78966e] text-white shadow-sm' : 'border-[#eeeee7] bg-white text-[#555e50] hover:border-[#98b38a] hover:bg-[#f0f5ed]', { 'elegida-azar': boleta.estado === 'disponible' && animadas.includes(boleta.numero) }]" :disabled="boleta.estado !== 'disponible'" :aria-pressed="boleta.estado === 'disponible' ? seleccion.includes(boleta.numero) : undefined" :aria-label="`Boleta ${boleta.numero}: ${estados[boleta.estado]}`" :title="estados[boleta.estado]" @click="alternar(boleta.numero)">{{ boleta.numero }}</button>
        </div>
      </section>
    </div>
    <div v-if="seleccion.length" class="fixed inset-x-0 bottom-0 z-20 border-t border-[#e9ece3] bg-white/95 px-5 py-4 shadow-[0_-10px_40px_rgba(43,55,38,.08)] backdrop-blur">
      <div class="mx-auto flex max-w-5xl items-center justify-between gap-4"><div class="min-w-0"><p class="text-sm font-bold">{{ seleccion.length }} {{ seleccion.length === 1 ? 'número elegido' : 'números elegidos' }}</p><p class="mt-1 truncate text-xs text-[#939a8e]">{{ seleccionOrdenada.join(' · ') }}</p></div><button type="button" class="btn h-12 rounded-2xl border-0 bg-[#73916a] px-6 text-white hover:bg-[#607f58]" @click="abrir">Continuar <span aria-hidden="true">→</span></button></div>
    </div>
    <dialog ref="modal" class="modal">
      <div class="modal-box max-w-md rounded-[2rem] bg-[#fffefa] p-6 sm:p-8">
        <button type="button" class="btn btn-circle btn-ghost btn-sm absolute right-5 top-5" aria-label="Cerrar" :disabled="enviando" @click="cerrar">✕</button>
        <template v-if="!solicitud">
          <span class="grid size-12 place-items-center rounded-2xl bg-[#edf3e9] text-2xl" aria-hidden="true">🐾</span>
          <h2 class="mt-5 text-2xl font-extrabold tracking-tight">¡Ya casi!</h2>
          <p class="mt-1 text-sm text-[#858c80]">Cuéntanos cómo contactarte.</p>
          <p class="mt-5 rounded-xl bg-[#f2f6ef] p-3 text-xs leading-relaxed text-[#61745a]"><strong>Tu selección:</strong> {{ seleccionOrdenada.join(' · ') }}</p>
          <form class="mt-5 space-y-4" @submit.prevent="enviar">
            <label class="block text-xs font-bold">Nombre<input v-model="nombre" class="input mt-2 w-full rounded-xl border-[#e5e9e1] bg-white" maxlength="150" required autocomplete="name" placeholder="Tu nombre" /></label>
            <label class="block text-xs font-bold">Teléfono o WhatsApp<input v-model="contacto" class="input mt-2 w-full rounded-xl border-[#e5e9e1] bg-white" maxlength="150" required autocomplete="tel" placeholder="Cómo podemos contactarte" /></label>
            <label class="block text-xs font-bold">Comprobante <span class="font-normal text-[#9ca397]">· opcional</span><input type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" class="file-input file-input-sm mt-2 w-full rounded-xl border-[#e5e9e1] bg-white" @change="archivo = ($event.target as HTMLInputElement).files?.[0] || null" /><span class="mt-1 block font-normal text-[#9ca397]">PDF o imagen, hasta 5 MB</span></label>
            <div v-if="error" class="rounded-xl bg-red-50 p-3 text-sm text-error" role="alert">
              <p>{{ error }}</p>
              <template v-if="noDisponibles.length"><p class="mt-1 font-bold">{{ noDisponibles.join(' · ') }}</p><button type="button" class="mt-2 font-bold underline" @click="quitarNoDisponibles">Quitar estos números</button><button type="button" class="ml-4 mt-2 font-bold underline" @click="quitarNoDisponibles(); cerrar()">Buscar otros</button></template>
            </div>
            <button type="submit" class="btn h-12 w-full rounded-xl border-0 bg-[#73916a] text-white hover:bg-[#607f58]" :disabled="enviando || !seleccion.length || !!noDisponibles.length">{{ enviando ? 'Guardando...' : 'Reservar números' }}</button>
            <p class="text-center text-xs text-[#9ca397]">La compra queda pendiente de aprobación.</p>
          </form>
        </template>
        <template v-else>
          <span class="grid size-12 place-items-center rounded-2xl bg-[#edf3e9] text-2xl" aria-hidden="true">✓</span>
          <h2 class="mt-5 text-2xl font-extrabold">¡Números reservados!</h2>
          <p class="mt-2 text-sm text-[#858c80]">Solicitud #{{ solicitud.id }} · Pendiente de aprobación</p>
          <p class="mt-5 rounded-xl bg-[#f2f6ef] p-3 text-sm text-[#61745a]">{{ solicitud.boletas.join(' · ') }}</p>
          <a :href="enlaceWhatsapp" target="_blank" rel="noopener noreferrer" class="btn mt-6 h-12 w-full rounded-xl border-0 bg-[#73916a] text-white hover:bg-[#607f58]">Enviar mensaje por WhatsApp ↗</a>
          <p class="mt-3 text-center text-xs text-[#9ca397]">Puedes enviar tu comprobante por WhatsApp.</p>
        </template>
      </div>
      <form method="dialog" class="modal-backdrop"><button :disabled="enviando">Cerrar</button></form>
    </dialog>
  </main>
</template>

<style scoped>
@media (prefers-reduced-motion: no-preference) {
  .elegida-azar { animation: aparecer-azar 700ms ease-out both; }
  @keyframes aparecer-azar {
    0% { transform: scale(.86); opacity: .5; }
    65% { transform: scale(1.06); opacity: 1; }
    100% { transform: scale(1); }
  }
}
</style>
