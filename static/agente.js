/* ===========================================================
   Asistente de formularios — panel flotante.

   Se incluye sólo en las páginas donde tiene sentido (Registros y
   Configuración) y sólo para administradores: la plantilla decide,
   este archivo no vuelve a comprobarlo porque el servidor ya rechaza
   a quien no corresponde.

   Construye su propio marcado para no duplicarlo en dos plantillas.
   =========================================================== */

(function () {
    'use strict';

    var panel, caja, texto, btnEnviar, btnBurbuja;
    var ocupado = false;

    var SALUDO = 'Soy el asistente de Bitácora. Descríbeme qué necesitas ' +
                 'registrar y te armo el formulario, reutilizando los campos ' +
                 'que tu empresa ya tiene.\n\n' +
                 'También creo proyectos, tableros y gráficos: dime algo como ' +
                 '«una torta de horas de paro por causa en el tablero de ' +
                 'Mantenimiento».\n\n' +
                 'Puedes adjuntar un formato que ya uses —Excel, Word, PDF o ' +
                 'una foto del papel— y lo leo por ti.\n\n' +
                 'No consulto registros ni genero informes.';

    var MAX_MB = 10;

    // ── Utilidades ──────────────────────────────────────────

    function esc(v) {
        return String(v == null ? '' : v).replace(/[&<>"']/g, function (m) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;',
                     '"': '&quot;', "'": '&#39;' }[m];
        });
    }

    var NOMBRE_TIPO = {
        texto_corto: 'texto', texto_largo: 'texto largo', numero: 'número',
        imagen: 'imagen', fecha: 'fecha', hora: 'hora',
        seleccion: 'selección múltiple', seleccion_unica: 'selección',
        adjunto: 'adjunto', booleano: 'sí/no',
        moneda: 'moneda', porcentaje: 'porcentaje'
    };

    var NOMBRE_GRAFICO = {
        barras:   'Barras', linea: 'Línea temporal', dona: 'Dona',
        pareto:   'Pareto (80/20)', tarjetas: 'Tarjetas',
        tabla:    'Tabla de datos'
    };

    function alFinal() { caja.scrollTop = caja.scrollHeight; }

    // ── Pintado ─────────────────────────────────────────────

    function pintarMensaje(rol, contenido) {
        var div = document.createElement('div');
        div.className = 'ag-msg ' + (rol === 'usuario' ? 'usuario' : 'asistente');
        div.textContent = contenido || '';
        caja.appendChild(div);
        alFinal();
        return div;
    }

    function pintarPropuesta(propuesta, avisos, mensajeId) {
        var div = document.createElement('div');
        div.className = 'ag-propuesta';

        var soloCampos = propuesta.tipo === 'campos';
        var esEdicion  = propuesta.tipo === 'editar_formulario';
        var esCampo    = propuesta.tipo === 'editar_campo';

        // Un cambio de campo global se pinta distinto: no es una lista de
        // campos, es un campo con su alcance.
        if (esCampo) {
            var cambioNombre = propuesta.nombre !== propuesta.nombre_actual
                ? '<div class="ag-campo"><span class="ag-tag nuevo">nombre</span>' +
                  '<span>' + esc(propuesta.nombre_actual) + ' → ' +
                  esc(propuesta.nombre) + '</span></div>'
                : '';

            var opcionesQuitadas = (propuesta.opciones_quitadas || [])
                .map(function (o) {
                    return '<div class="ag-campo">' +
                             '<span class="ag-tag quita">sale</span>' +
                             '<span>' + esc(o.opcion) + '</span>' +
                             '<span class="ag-tipo">' +
                                (o.registros ? o.registros + ' registro(s)'
                                             : 'sin uso') + '</span>' +
                           '</div>';
                }).join('');

            var antesOpc = propuesta.opciones_actuales || [];
            var opcionesNuevas = (propuesta.opciones || [])
                .filter(function (o) { return antesOpc.indexOf(o) === -1; })
                .map(function (o) {
                    return '<div class="ag-campo">' +
                             '<span class="ag-tag nuevo">entra</span>' +
                             '<span>' + esc(o) + '</span></div>';
                }).join('');

            div.innerHTML =
                '<h5>' + esc(propuesta.nombre_actual) + '</h5>' +
                '<div class="ag-resumen">' +
                    esc(NOMBRE_TIPO[propuesta.tipo_campo] || propuesta.tipo_campo) +
                    ' · lo usan ' + propuesta.formularios_que_lo_usan +
                    ' formulario(s) · ' + propuesta.registros_con_datos +
                    ' registro(s) con datos</div>' +
                '<div class="ag-campos">' +
                    (cambioNombre + opcionesNuevas + opcionesQuitadas ||
                     '<div class="ag-campo"><span>Sin cambios.</span></div>') +
                '</div>' +
                ((avisos && avisos.length)
                    ? '<div class="ag-avisos">' + avisos.map(function (a) {
                          return '<div>' + esc(a) + '</div>'; }).join('') +
                      '</div>'
                    : '') +
                '<button class="ag-crear">Guardar cambio</button>';

            div.querySelector('.ag-crear')
               .addEventListener('click', function () {
                   crear(mensajeId, this, true);
               });

            caja.appendChild(div);
            alFinal();
            return;
        }

        // ── Tableros y gráficos ──
        // No tienen lista de campos: lo que el usuario revisa antes de
        // confirmar es qué se va a graficar y en qué tablero cae.
        var esTablero = propuesta.tipo === 'tablero';
        var esGrafico = propuesta.tipo === 'grafico' ||
                        propuesta.tipo === 'editar_grafico';

        if (esTablero || esGrafico) {
            var tituloBI, resumenBI, filasBI, botonBI;

            if (esTablero) {
                var renombra = propuesta.accion === 'renombrar';
                tituloBI  = esc(propuesta.nombre);
                resumenBI = renombra
                    ? 'Cambio de nombre'
                    : 'Tablero nuevo, sin gráficos todavía';
                filasBI = renombra
                    ? '<div class="ag-campo">' +
                        '<span class="ag-tag nuevo">nombre</span>' +
                        '<span>' + esc(propuesta.nombre_actual) + ' → ' +
                        esc(propuesta.nombre) + '</span></div>'
                    : '';
                botonBI = renombra ? 'Renombrar tablero' : 'Crear tablero';

            } else {
                var editando = propuesta.tipo === 'editar_grafico';

                tituloBI = esc(propuesta.titulo);
                if (editando && propuesta.titulo_anterior &&
                    propuesta.titulo_anterior !== propuesta.titulo) {
                    tituloBI += ' <span class="ag-antes">antes: ' +
                                esc(propuesta.titulo_anterior) + '</span>';
                }

                resumenBI = esc(NOMBRE_GRAFICO[propuesta.tipo_grafico] ||
                                propuesta.tipo_grafico) +
                            ' · en «' + esc(propuesta.tablero_nombre) + '»' +
                            (propuesta.tablero_nuevo ? ' (tablero nuevo)' : '');

                // El resumen lo arma el servidor en prosa: "Suma de Horas
                // de paro por Causa". Es lo único que de verdad hay que
                // leer para saber si el agente entendió bien.
                filasBI = '<div class="ag-campo">' +
                            '<span class="ag-tag ' +
                              (editando ? 'conserva' : 'nuevo') + '">muestra</span>' +
                            '<span>' + esc(propuesta.resumen) + '</span></div>';

                if (editando && propuesta.tipo_anterior &&
                    propuesta.tipo_anterior !== propuesta.tipo_grafico) {
                    filasBI += '<div class="ag-campo">' +
                                 '<span class="ag-tag quita">tipo</span>' +
                                 '<span>' +
                                   esc(NOMBRE_GRAFICO[propuesta.tipo_anterior] ||
                                       propuesta.tipo_anterior) + ' → ' +
                                   esc(NOMBRE_GRAFICO[propuesta.tipo_grafico] ||
                                       propuesta.tipo_grafico) +
                                 '</span></div>';
                }

                botonBI = editando ? 'Guardar cambios' : 'Crear gráfico';
            }

            div.innerHTML =
                '<h5>' + tituloBI + '</h5>' +
                '<div class="ag-resumen">' + resumenBI + '</div>' +
                (filasBI ? '<div class="ag-campos">' + filasBI + '</div>' : '') +
                ((avisos && avisos.length)
                    ? '<div class="ag-avisos">' + avisos.map(function (a) {
                          return '<div>' + esc(a) + '</div>'; }).join('') +
                      '</div>'
                    : '') +
                '<button class="ag-crear">' + botonBI + '</button>';

            div.querySelector('.ag-crear')
               .addEventListener('click', function () {
                   crear(mensajeId, this, propuesta.tipo === 'editar_grafico');
               });

            caja.appendChild(div);
            alFinal();
            return;
        }

        if (propuesta.tipo === 'proyecto') {
            var datos = (propuesta.detalle || []).map(function (d) {
                return '<div class="ag-campo">' +
                         '<span class="ag-dato">' + esc(d.nombre) + '</span>' +
                         '<span class="ag-tipo">' + esc(d.valor) + '</span>' +
                       '</div>';
            }).join('');

            var forms = (propuesta.formularios || []).map(function (f) {
                return '<div class="ag-campo">' +
                         '<span class="ag-tag nuevo">formulario</span>' +
                         '<span>' + esc(f.nombre) + '</span>' +
                       '</div>';
            }).join('');

            var periodo = '';
            if (propuesta.fecha_inicio || propuesta.fecha_fin) {
                periodo = ' · ' + (propuesta.fecha_inicio || 'sin inicio') +
                          ' a ' + (propuesta.fecha_fin || 'sin fin');
            }

            div.innerHTML =
                '<h5>' + esc(propuesta.nombre) + '</h5>' +
                '<div class="ag-resumen">' + esc(propuesta.tipo_nombre) +
                    periodo + '</div>' +
                '<div class="ag-campos">' + (datos + forms) + '</div>' +
                ((avisos && avisos.length)
                    ? '<div class="ag-avisos">' + avisos.map(function (a) {
                          return '<div>' + esc(a) + '</div>'; }).join('') +
                      '</div>'
                    : '') +
                '<button class="ag-crear">Crear proyecto</button>';

            div.querySelector('.ag-crear')
               .addEventListener('click', function () {
                   crear(mensajeId, this, false, 'Crear proyecto');
               });

            caja.appendChild(div);
            alFinal();
            return;
        }

        function fila(etiqueta, clase, nombre, tipo, extra) {
            return '<div class="ag-campo">' +
                     '<span class="ag-tag ' + clase + '">' + etiqueta + '</span>' +
                     '<span>' + esc(nombre) + '</span>' +
                     '<span class="ag-tipo">' +
                        esc(extra || NOMBRE_TIPO[tipo] || tipo) + '</span>' +
                   '</div>';
        }

        var campos = (propuesta.campos || []).map(function (c) {
            var nuevo = c.accion === 'crear';
            var etiqueta, clase;

            if (esEdicion) {
                etiqueta = c.nuevo_en_formulario ? 'se agrega' : 'se conserva';
                clase    = c.nuevo_en_formulario ? 'nuevo' : 'conserva';
            } else if (soloCampos) {
                etiqueta = nuevo ? 'nuevo' : 'ya la tienes';
                clase    = nuevo ? 'nuevo' : 'reuso';
            } else {
                etiqueta = nuevo ? 'nuevo' : 'ya existe';
                clase    = nuevo ? 'nuevo' : 'reuso';
            }

            var nombre = esc(c.nombre) +
                         (!soloCampos && c.requerido ? ' *' : '');
            return fila(etiqueta, clase, nombre, c.tipo);
        }).join('');

        // Los campos que salen van aparte y al final: son lo que el
        // usuario más necesita revisar antes de confirmar.
        if (esEdicion && (propuesta.quitados || []).length) {
            campos += propuesta.quitados.map(function (c) {
                var n = c.registros_afectados;
                return fila('se quita', 'quita', c.nombre, c.tipo,
                            n ? n + ' registro(s) con datos' : 'sin datos');
            }).join('');
        }

        var bloqueAvisos = (avisos && avisos.length)
            ? '<div class="ag-avisos">' +
                avisos.map(function (a) { return '<div>' + esc(a) + '</div>'; }).join('') +
              '</div>'
            : '';

        var titulo, resumen, textoBoton;
        if (soloCampos) {
            titulo  = 'Campos globales';
            resumen = propuesta.nuevos + ' por crear' +
                      (propuesta.reusados
                          ? ' · ' + propuesta.reusados + ' que ya tenías'
                          : '');
            textoBoton = propuesta.nuevos === 1
                ? 'Crear el campo' : 'Crear los campos';
        } else if (esEdicion) {
            titulo = esc(propuesta.nombre);
            if (propuesta.nombre_actual &&
                propuesta.nombre_actual !== propuesta.nombre) {
                titulo += ' <span class="ag-antes">antes: ' +
                          esc(propuesta.nombre_actual) + '</span>';
            }
            var quitados = (propuesta.quitados || []).length;
            resumen = (propuesta.campos || []).length + ' campos al final · ' +
                      propuesta.agregados + ' se agregan · ' +
                      quitados + ' se quitan';
            textoBoton = 'Guardar cambios';
        } else {
            titulo  = esc(propuesta.nombre);
            resumen = (propuesta.campos || []).length + ' campos · ' +
                      propuesta.reusados + ' reutilizados · ' +
                      propuesta.nuevos + ' nuevos';
            textoBoton = 'Crear formulario';
        }

        div.innerHTML =
            '<h5>' + titulo + '</h5>' +
            '<div class="ag-resumen">' + resumen + '</div>' +
            '<div class="ag-campos">' + campos + '</div>' +
            bloqueAvisos +
            '<button class="ag-crear">' + textoBoton + '</button>';

        div.querySelector('.ag-crear')
           .addEventListener('click', function () {
               crear(mensajeId, this, esEdicion);
           });

        caja.appendChild(div);
        alFinal();
    }

    // ── Conversación ────────────────────────────────────────

    async function cargar() {
        try {
            var res  = await fetch('/api/agente/conversacion');
            var data = await res.json();
            if (!data.success) throw new Error();

            caja.innerHTML = '';
            if (!data.mensajes.length) {
                pintarMensaje('asistente', SALUDO);
                return;
            }
            data.mensajes.forEach(function (m) {
                pintarMensaje(m.rol, m.contenido);
                if (m.propuesta) pintarPropuesta(m.propuesta, [], m.id);
            });
        } catch (e) {
            caja.innerHTML = '';
            pintarMensaje('asistente', 'No pude cargar la conversación.');
        }
    }

    async function enviar() {
        var valor = texto.value.trim();
        if (!valor || ocupado) return;

        ocupado = true;
        btnEnviar.disabled = true;
        texto.value = '';
        texto.style.height = '40px';

        pintarMensaje('usuario', valor);
        var esperando = pintarMensaje('asistente', 'Pensando…');
        esperando.classList.add('escribiendo');

        try {
            var res = await fetch('/api/agente/mensaje', {
                method:  'POST',
                headers: { 'Content-Type': 'application/json' },
                body:    JSON.stringify({ texto: valor })
            });
            var data = await res.json();
            esperando.remove();

            if (!data.success) {
                pintarMensaje('asistente', data.error || 'No pude responder.');
                return;
            }

            pintarMensaje('asistente', data.contenido);
            if (data.propuesta) {
                pintarPropuesta(data.propuesta, data.avisos, data.mensaje_id);
            }
        } catch (e) {
            esperando.remove();
            pintarMensaje('asistente', 'Se perdió la conexión. Intenta de nuevo.');
        } finally {
            ocupado = false;
            btnEnviar.disabled = false;
            texto.focus();
        }
    }

    async function subirArchivo(archivo) {
        if (ocupado) return;

        if (archivo.size > MAX_MB * 1024 * 1024) {
            pintarMensaje('asistente',
                'Ese archivo pesa más de ' + MAX_MB + ' MB.');
            return;
        }

        ocupado = true;
        btnEnviar.disabled = true;

        // La burbuja aparece de una con el nombre, y se reemplaza después
        // por lo que el agente leyó: así hay respuesta inmediata sin
        // dejar dos mensajes redundantes en el hilo.
        var burbuja   = pintarMensaje('usuario', '📎 ' + archivo.name);
        var esperando = pintarMensaje('asistente', 'Leyendo el archivo…');
        esperando.classList.add('escribiendo');

        var cuerpo = new FormData();
        cuerpo.append('archivo', archivo);

        try {
            var res  = await fetch('/api/agente/archivo',
                                   { method: 'POST', body: cuerpo });
            var data = await res.json();
            esperando.remove();

            if (!data.success) {
                burbuja.textContent = '📎 ' + archivo.name;
                pintarMensaje('asistente', data.error || 'No pude leer el archivo.');
                return;
            }

            if (data.lectura) burbuja.textContent = data.lectura;

            pintarMensaje('asistente', data.contenido);
            if (data.propuesta) {
                pintarPropuesta(data.propuesta, data.avisos, data.mensaje_id);
            }
        } catch (e) {
            esperando.remove();
            pintarMensaje('asistente', 'Se perdió la conexión al subir el archivo.');
        } finally {
            ocupado = false;
            btnEnviar.disabled = false;
            alFinal();
        }
    }

    async function crear(mensajeId, boton, esEdicion) {
        // Se guarda la etiqueta real del botón: si falla, hay que
        // devolverlo a lo que decía. Antes volvía siempre a "Crear
        // formulario", aunque fuera un proyecto o un tablero.
        var etiquetaOriginal = boton.textContent;

        boton.disabled = true;
        boton.textContent = esEdicion ? 'Guardando…' : 'Creando…';

        try {
            var res = await fetch('/api/agente/crear', {
                method:  'POST',
                headers: { 'Content-Type': 'application/json' },
                body:    JSON.stringify({ mensaje_id: mensajeId })
            });
            var data = await res.json();

            if (!data.success) {
                boton.disabled = false;
                boton.textContent = etiquetaOriginal;
                pintarMensaje('asistente', data.error || 'No se pudo crear.');
                return;
            }

            // Tableros y gráficos viven en Analítica, no en Configuración.
            // Se abre el tablero directamente: un gráfico sin verlo
            // dibujado no le dice nada a nadie.
            if (data.tipo === 'tablero' || data.tipo === 'grafico') {
                boton.textContent = data.tipo === 'tablero'
                    ? 'Tablero listo' : 'Gráfico listo';
                pintarMensaje('asistente',
                    'Listo. Te llevo al tablero para que lo veas.');
                setTimeout(function () {
                    window.location.href = '/analitica/tablero/' + data.tablero_id;
                }, 1200);
                return;
            }

            // Un proyecto tampoco vive en Configuración: va a la lista
            // de proyectos, que es otra página.
            if (data.tipo === 'proyecto') {
                boton.textContent = 'Proyecto creado';
                pintarMensaje('asistente',
                    'Listo. Te llevo a la lista de proyectos.');
                setTimeout(function () {
                    window.location.href = '/registros';
                }, 1200);
                return;
            }

            var aCampos    = data.tipo === 'campos' || data.tipo === 'campo';
            var seccion    = aCampos ? 'campos' : 'formularios';
            var recargar   = aCampos ? 'cargarCampos' : 'cargarFormularios';
            var soloCampos = data.tipo === 'campos';

            boton.textContent = soloCampos ? 'Campos creados'
                              : esEdicion  ? 'Cambios guardados'
                                           : 'Formulario creado';
            pintarMensaje('asistente', soloCampos
                ? 'Listos. Te los muestro en Gestión de Campos.'
                : esEdicion
                    ? 'Guardado. Te llevo al formulario para que lo revises.'
                    : 'Listo. Lo abro en el constructor para que lo revises.');

            setTimeout(function () {
                // Si ya estamos en Configuración, cambiar sólo el ancla no
                // recarga la página: hay que mover la sección a mano.
                if (window.location.pathname === '/configuracion') {
                    window.location.hash = seccion;
                    if (typeof mostrarSeccion === 'function') {
                        mostrarSeccion(seccion);
                    }
                    if (typeof window[recargar] === 'function') {
                        window[recargar]();
                    }
                    cerrar();
                } else {
                    window.location.href = '/configuracion#' + seccion;
                }
            }, 1200);

        } catch (e) {
            boton.disabled = false;
            boton.textContent = etiquetaOriginal;
            pintarMensaje('asistente', 'Se perdió la conexión.');
        }
    }

    async function reiniciar() {
        if (ocupado) return;
        await fetch('/api/agente/nueva', { method: 'POST' });
        caja.innerHTML = '';
        pintarMensaje('asistente', SALUDO);
    }

    // ── Montaje ─────────────────────────────────────────────

    function abrir() {
        panel.classList.add('abierto');
        btnBurbuja.classList.add('oculto');
        if (!caja.children.length) cargar();
        texto.focus();
    }

    function cerrar() {
        panel.classList.remove('abierto');
        btnBurbuja.classList.remove('oculto');
    }

    function montar() {
        btnBurbuja = document.createElement('button');
        btnBurbuja.className = 'ag-boton';
        btnBurbuja.title = 'Asistente de formularios';
        btnBurbuja.innerHTML = '<i class="fas fa-wand-magic-sparkles"></i>';
        btnBurbuja.addEventListener('click', abrir);

        panel = document.createElement('div');
        panel.className = 'ag-panel';
        panel.innerHTML =
            '<div class="ag-cabecera">' +
                '<i class="fas fa-wand-magic-sparkles" style="color:var(--naranja,#FFAF33)"></i>' +
                '<h4>Asistente de formularios</h4>' +
                '<button class="ag-nueva" title="Empezar de nuevo">' +
                    '<i class="fas fa-rotate-left"></i></button>' +
                '<button class="ag-cerrar" title="Cerrar">' +
                    '<i class="fas fa-times"></i></button>' +
            '</div>' +
            '<div class="ag-mensajes"></div>' +
            '<div class="ag-entrada">' +
                '<input type="file" class="ag-archivo" hidden ' +
                       'accept=".xlsx,.xlsm,.docx,.pdf,.png,.jpg,.jpeg,.webp">' +
                '<button class="ag-adjuntar" title="Adjuntar un formato">' +
                    '<i class="fas fa-paperclip"></i></button>' +
                '<textarea placeholder="Describe el formulario, o adjunta un formato" ' +
                          'rows="1"></textarea>' +
                '<button class="ag-enviar"><i class="fas fa-paper-plane"></i></button>' +
            '</div>';

        document.body.appendChild(btnBurbuja);
        document.body.appendChild(panel);

        caja      = panel.querySelector('.ag-mensajes');
        texto     = panel.querySelector('textarea');
        btnEnviar = panel.querySelector('.ag-enviar');

        panel.querySelector('.ag-cerrar').addEventListener('click', cerrar);
        panel.querySelector('.ag-nueva').addEventListener('click', reiniciar);
        btnEnviar.addEventListener('click', enviar);

        var entradaArchivo = panel.querySelector('.ag-archivo');
        panel.querySelector('.ag-adjuntar').addEventListener('click', function () {
            if (!ocupado) entradaArchivo.click();
        });
        entradaArchivo.addEventListener('change', function () {
            if (this.files && this.files[0]) subirArchivo(this.files[0]);
            // Se limpia para que subir el MISMO archivo otra vez vuelva a
            // disparar el evento; si no, el segundo intento no hace nada.
            this.value = '';
        });

        // Enter envía; Shift+Enter hace salto de línea.
        texto.addEventListener('keydown', function (e) {
            if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); enviar(); }
        });
        texto.addEventListener('input', function () {
            this.style.height = '40px';
            this.style.height = Math.min(this.scrollHeight, 110) + 'px';
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', montar);
    } else {
        montar();
    }
})();
