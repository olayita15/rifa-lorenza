export default defineEventHandler((event) => {
  const path = getRequestURL(event).pathname
  if (path.startsWith('/api/csrf/') || path.startsWith('/api/aleatorias/') || path.startsWith('/api/administrador/') || path.startsWith('/api/boletas/') || path.startsWith('/api/solicitudes/') || path.startsWith('/admin/') || path.startsWith('/static/') || path.startsWith('/comprobantes/')) {
    const backend = useRuntimeConfig(event).backendUrl.replace(/\/$/, '')
    return proxyRequest(event, `${backend}${event.path}`, { headers: { 'x-forwarded-host': getRequestHeader(event, 'host') || 'localhost' }, fetchOptions: { redirect: 'manual' } })
  }
})
