(() => {
  function iniciar() {
    const origen = document.getElementById('id_boletas_from');
    const destino = document.getElementById('id_boletas_to');
    if (!origen || !destino || !window.SelectBox?.cache[origen.id]) return;

    const caja = document.createElement('div');
    caja.style.cssText = 'display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;margin:0 0 1rem';
    const etiqueta = document.createElement('label');
    etiqueta.textContent = 'Cantidad al azar';
    etiqueta.htmlFor = 'cantidad-aleatoria';
    const cantidad = document.createElement('input');
    cantidad.type = 'number';
    cantidad.id = 'cantidad-aleatoria';
    cantidad.min = '1';
    cantidad.max = '1000';
    cantidad.value = '1';
    cantidad.style.cssText = 'width:5rem;padding:.5rem;border:1px solid #cbd5e1;border-radius:.5rem';
    const boton = document.createElement('button');
    boton.type = 'button';
    boton.textContent = 'Elegir al azar';
    boton.className = 'button';
    boton.style.cssText = 'padding:.55rem .8rem;border-radius:.5rem;background:#73916a;color:white;cursor:pointer';
    const mensaje = document.createElement('span');
    mensaje.setAttribute('role', 'status');
    mensaje.style.cssText = 'width:100%;font-size:.875rem';
    caja.append(etiqueta, cantidad, boton, mensaje);
    origen.closest('.selector')?.before(caja);

    boton.addEventListener('click', async () => {
      const valor = Number(cantidad.value);
      if (!Number.isInteger(valor) || valor < 1 || valor > 1000) {
        mensaje.textContent = 'Indica una cantidad entre 1 y 1000.';
        return;
      }
      boton.disabled = true;
      mensaje.textContent = 'Buscando números disponibles…';
      try {
        const params = new URLSearchParams({cantidad: String(valor)});
        for (const item of window.SelectBox.cache[destino.id]) params.append('excluir', item.text.trim());
        const respuesta = await fetch(`/api/aleatorias/?${params}`, {cache: 'no-store'});
        const datos = await respuesta.json();
        if (!respuesta.ok) throw new Error(datos.error || 'No se pudo elegir los números.');
        const filtro = document.getElementById('id_boletas_input');
        if (filtro) filtro.value = '';
        window.SelectBox.filter(origen.id, '');
        const elegidos = new Set(datos.boletas);
        let encontrados = 0;
        for (const opcion of origen.options) {
          opcion.selected = elegidos.has(opcion.text.trim());
          if (opcion.selected) encontrados++;
        }
        if (encontrados !== elegidos.size) throw new Error('La lista cambió. Guarda tus datos y vuelve a abrir el formulario.');
        window.SelectBox.move(origen.id, destino.id);
        window.SelectBox.sort(destino.id);
        window.SelectBox.redisplay(destino.id);
        destino.dispatchEvent(new Event('change', {bubbles: true}));
        mensaje.textContent = `Elegidos: ${datos.boletas.join(' · ')}`;
        if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
          destino.animate([{opacity: 0.55}, {opacity: 1}], {duration: 400, easing: 'ease-out'});
        }
      } catch (error) {
        mensaje.textContent = error.message || 'No se pudo elegir los números.';
      } finally {
        boton.disabled = false;
      }
    });
  }
  if (document.readyState === 'complete') iniciar();
  else window.addEventListener('load', iniciar, {once: true});
})();
