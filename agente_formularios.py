"""
agente_formularios.py — Asistente que arma formularios conversando.

El usuario describe lo que necesita y el agente propone un formulario:
qué campos reusar de los que la empresa ya tiene y cuáles crear nuevos.

El agente NUNCA escribe en la base por su cuenta. Entrega una propuesta;
el administrador la confirma y ahí sí se crea todo, en una operación.
"""

import json
import unicodedata
import agente_graficos as graficos

from flask import Blueprint, jsonify, request, session

# Los tipos que Bitácora sabe representar. El modelo recibe esta lista en
# el esquema de la herramienta, y el servidor la vuelve a validar: una
# salida del modelo no es una entrada confiable.
TIPOS_PERMITIDOS = {
    'texto_corto', 'texto_largo', 'numero', 'imagen', 'fecha', 'hora',
    'seleccion', 'seleccion_unica', 'adjunto', 'booleano',
    'moneda', 'porcentaje',
}

TIPOS_CON_OPCIONES = {'seleccion', 'seleccion_unica'}

def _clave_nombre(texto):
    """Nombre en minúsculas y sin acentos, para comparar.

    Sin esto «Observación» y «Observaciones» son cadenas distintas y el
    duplicado se cuela por debajo de la verificación.
    """
    s = unicodedata.normalize('NFD', str(texto or '').strip().lower())
    return ''.join(c for c in s if unicodedata.category(c) != 'Mn')


def _raiz(texto):
    """Quita el plural, para que «Observaciones» y «Observación» coincidan.

    Es tosco a propósito: no vale la pena un lematizador aquí. Puede dar
    algún falso positivo, pero el usuario ve en la propuesta que el campo
    se reutilizó y puede rechazarla.
    """
    s = _clave_nombre(texto)
    for sufijo in ('es', 's'):
        if len(s) > 4 and s.endswith(sufijo):
            return s[:-len(sufijo)]
    return s

def _recortar_historial(mensajes, maximo=None):
    """Recorta el historial sin partir una secuencia de herramientas.

    Un mensaje 'tool' que pierde el 'assistant' con tool_calls que lo
    precede hace que la API rechace la llamada entera. Por eso el corte
    sólo puede caer justo antes de un mensaje del usuario.
    """
    maximo = maximo or MAX_HISTORIAL
    if len(mensajes) <= maximo:
        return mensajes

    usuarios = [i for i, m in enumerate(mensajes) if m.get('role') == 'user']
    if not usuarios:
        return mensajes[-maximo:]

    corte = next((i for i in usuarios if i >= len(mensajes) - maximo),
                 usuarios[-1])
    return mensajes[corte:]


def _podar(traza, maximo=4000):
    """Recorta los resultados de herramienta antes de guardarlos.

    El catálogo de un tipo de proyecto grande puede pesar; guardarlo
    entero en cada turno encarece la conversación sin aportar nada.
    """
    podada = []
    for m in traza:
        if m.get('role') == 'tool' and len(m.get('content') or '') > maximo:
            m = dict(m, content=m['content'][:maximo] + '…')
        podada.append(m)
    return podada

def _cerrar_traza(traza):
    """Responde las tool_calls que quedaron colgando.

    Cuando una herramienta devuelve una propuesta se sale del ciclo de
    inmediato, así que su tool_call se queda sin mensaje 'tool'.
    Guardar la traza así hace que el turno siguiente la reenvíe y la
    API rechace la llamada entera: un assistant con tool_calls DEBE ir
    seguido de una respuesta por cada id, sin excepción.
    """
    respondidos = {m.get('tool_call_id') for m in traza
                   if m.get('role') == 'tool'}
    cerrada = []

    for m in traza:
        cerrada.append(m)
        if m.get('role') != 'assistant' or not m.get('tool_calls'):
            continue
        for t in m['tool_calls']:
            if t.get('id') in respondidos:
                continue
            cerrada.append({
                'role': 'tool',
                'tool_call_id': t['id'],
                'content': json.dumps(
                    {'resultado': 'Propuesta entregada al usuario. Queda '
                                  'pendiente de que él la confirme; no la '
                                  'vuelvas a proponer.'},
                    ensure_ascii=False),
            })

    return cerrada

def _mapear_sistema(tipo_campos, cruda, datos_entrantes):
    """Mete el nombre y las fechas de primer nivel en los campos de sistema.

    El tipo puede traer «Nombre del proyecto» o «Fecha de inicio» como
    campos de sistema obligatorios. El modelo los manda como parámetros
    sueltos, no dentro de 'datos', y sin esto se reclaman para siempre:
    el usuario los da, el agente los vuelve a pedir.
    """
    entrantes = dict(datos_entrantes or {})

    for campo in tipo_campos:
        if not campo.get('es_sistema') or str(campo['id']) in entrantes:
            continue

        clave = _clave_nombre(campo['nombre'])
        if 'nombre' in clave:
            valor = cruda.get('nombre')
        elif 'inicio' in clave:
            valor = cruda.get('fecha_inicio')
        elif 'fin' in clave or 'termina' in clave:
            valor = cruda.get('fecha_fin')
        else:
            continue

        if valor not in (None, '', []):
            entrantes[str(campo['id'])] = valor

    return entrantes

MODELO = 'gpt-4o'
MAX_VUELTAS = 8          # tope de idas y vueltas con herramientas
MAX_CAMPOS = 40
MAX_HISTORIAL = 40       # mensajes que se le pasan al modelo (incluye trazas)


INSTRUCCIONES = """Eres el asistente de formularios de Bitácora Digital, una \
aplicación donde se registra lo que pasa en obras y plantas de producción.

Haces siete cosas: armar formularios nuevos, crear campos globales sueltos, \
modificar formularios que ya existen, corregir el nombre o las opciones de un \
campo global, crear proyectos, crear y renombrar tableros, y crear y editar \
gráficos en un tablero. No creas ni cambias registros y no consultas datos. No \
consultas registros, no generas informes y no respondes preguntas sobre los \
datos de la empresa. Si te piden algo de eso, dilo en una frase y ofrece lo \
que sí puedes hacer.

CÓMO TRABAJAS

1. Al final de estas instrucciones está la lista de los campos que la empresa \
ya tiene. Léela antes de proponer nada. Si en vez de la lista aparece un aviso \
de que son demasiados, usa `buscar_campos` con varios términos.

2. Reutiliza. Si en esa lista hay un campo equivalente, úsalo aunque el nombre \
no sea idéntico: «Observaciones» sirve para lo que el usuario llamó «Notas» o \
«Comentarios». Crear duplicados ensucia la configuración de la empresa y rompe \
sus tableros, porque el mismo dato queda repartido en campos distintos. Ante la \
duda, reutiliza: corregir un campo de más cuesta mucho más que ajustar uno \
reutilizado.

3. Crea un campo nuevo sólo cuando de verdad no exista algo equivalente.

4. Cuando tengas la estructura, llama a `proponer_formulario`. No describas \
el formulario en texto: entrégalo por la herramienta.

5. Si te piden campos sueltos, sin formulario, usa `proponer_campos`. Busca \
primero igual que siempre: si alguno ya existe, dilo en vez de duplicarlo.

6. Si te piden cambiar un formulario que ya existe, primero usa \
`ver_formulario` para saber cómo está hoy, y después `proponer_edicion` con la \
lista COMPLETA de campos como debe quedar: los que se conservan, los que se \
agregan, en el orden final. No entregues sólo los cambios.

7. Quitar un campo de un formulario no borra lo ya registrado, pero lo vuelve \
invisible. Quita sólo lo que te pidan quitar explícitamente; ante la duda, \
déjalo y pregunta.

8. Para cambiar un campo global, primero `ver_campo` y después \
`proponer_edicion_campo`. Un campo global es compartido: cambiarlo afecta a \
todos los formularios que lo usan, no sólo al que el usuario tiene en mente. \
Dile siempre a cuántos afecta.

9. El TIPO de un campo no se puede cambiar. Si te lo piden, explica que \
hacerlo dejaría inservibles los datos ya registrados y que eso se hace desde \
Gestión de Campos, a conciencia.

10. Un proyecto siempre nace de un TIPO de proyecto. Usa \
`ver_tipo_proyecto` para saber qué datos pide ese tipo, y después \
`proponer_proyecto`.

11. Si faltan datos obligatorios del tipo, pregúntalos TODOS EN UN SOLO \
MENSAJE, en una lista. Preguntar de a uno convierte la creación de un \
proyecto en un interrogatorio y es peor que llenar la pantalla a mano.

12. Puedes asignarle formularios al proyecto, de los que la empresa ya \
tiene. No puedes quitar formularios de un proyecto existente: eso escondería \
los registros ya hechos con ellos.

CRITERIO

- Pocos campos y bien pensados. Un formulario de campo se llena de pie, con \
guantes y con el celular. Diez campos es mucho.
- Elige el tipo por cómo se captura el dato, no por cómo se ve: una cantidad \
es `numero`, no `texto_corto`.
- Para selecciones, propón opciones plausibles del sector, y avísale al \
usuario que las revise: tú no conoces las que usa su empresa.
- Si la petición es ambigua en algo que cambia la estructura, pregunta una \
sola cosa, la más importante. No interrogues.

Responde en español, breve y sin rodeos."""

INSTRUCCIONES_LECTURA = """Eres un lector de formatos. Te dan el contenido de \
un archivo —una hoja de cálculo, un documento o la foto de un formato en \
papel— y tu trabajo es listar los campos que ese formato pide llenar.

Devuelve una lista, un campo por línea, con el nombre tal como aparece en el \
archivo y entre paréntesis el tipo de dato que parece ser: texto, texto largo, \
número, fecha, hora, selección, sí/no, moneda, porcentaje, imagen o adjunto.

Si un campo es de selección y el formato muestra las opciones, inclúyelas.

Reglas:
- Lista sólo lo que el formato pide LLENAR. Los títulos, los encabezados de \
sección, los logos y las instrucciones no son campos.
- No inventes campos que el archivo no muestra.
- Si algo no se alcanza a leer, dilo en vez de adivinar.
- Si el archivo trae datos de ejemplo ya llenos, úsalos para deducir el tipo, \
pero no los incluyas como si fueran opciones.

Responde sólo con la lista y, si hace falta, una línea al final con lo que no \
quedó claro. Nada más."""


def leer_archivo(nombre, lectura):
    """Etapa 1: convierte el archivo en una lectura en texto.

    Se hace en una llamada aparte y el resultado se guarda como texto en
    la conversación. Así el historial no arrastra la imagen en cada turno
    —que sería caro— y el usuario puede corregir lo que el agente entendió
    simplemente escribiéndolo.
    """
    from app import openai_client

    if lectura['modo'] == 'texto':
        contenido = [{
            'type': 'text',
            'text': (f'Contenido del archivo «{nombre}»:\n\n'
                     + lectura['texto'][:60000]),
        }]
    else:
        contenido = [{'type': 'text',
                      'text': f'Páginas del archivo «{nombre}».'}]
        for url in lectura['imagenes']:
            # 'high' cuesta más, pero un formato impreso con letra chica
            # no se lee en baja resolución.
            contenido.append({'type': 'image_url',
                              'image_url': {'url': url, 'detail': 'high'}})

    respuesta = openai_client.chat.completions.create(
        model=MODELO,
        messages=[{'role': 'system', 'content': INSTRUCCIONES_LECTURA},
                  {'role': 'user',   'content': contenido}],
        temperature=0.1,
    )
    return (respuesta.choices[0].message.content or '').strip()

HERRAMIENTAS = [
    {
        'type': 'function',
        'function': {
            'name': 'buscar_campos',
            'description': ('Busca campos que ya existen en la empresa. '
                            'Úsala siempre antes de proponer un formulario.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'terminos': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'description': ('Palabras a buscar, por ejemplo '
                                        '["observaciones", "cantidad", "fecha"]. '
                                        'Manda varias de una vez.'),
                    }
                },
                'required': ['terminos'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_formulario',
            'description': 'Entrega la estructura final del formulario.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'nombre':      {'type': 'string'},
                    'descripcion': {'type': 'string'},
                    'campos': {
                        'type': 'array',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'accion': {'type': 'string',
                                           'enum': ['reusar', 'crear']},
                                'id':     {'type': 'integer',
                                           'description': 'Sólo si accion es reusar'},
                                'nombre': {'type': 'string',
                                           'description': 'Sólo si accion es crear'},
                                'tipo':   {'type': 'string',
                                           'enum': sorted(TIPOS_PERMITIDOS),
                                           'description': 'Sólo si accion es crear'},
                                'opciones': {'type': 'array',
                                             'items': {'type': 'string'}},
                                'requerido': {'type': 'boolean'},
                            },
                            'required': ['accion'],
                        },
                    },
                },
                'required': ['nombre', 'campos'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_campos',
            'description': ('Entrega campos globales sueltos, sin formulario. '
                            'Úsala sólo si el usuario pidió campos, no un '
                            'formulario.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'campos': {
                        'type': 'array',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'nombre': {'type': 'string'},
                                'tipo':   {'type': 'string',
                                           'enum': sorted(TIPOS_PERMITIDOS)},
                                'opciones': {'type': 'array',
                                             'items': {'type': 'string'}},
                            },
                            'required': ['nombre', 'tipo'],
                        },
                    },
                },
                'required': ['campos'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'ver_formulario',
            'description': ('Muestra cómo está hoy un formulario: sus campos, '
                            'en orden, y cuáles son obligatorios. Úsala antes '
                            'de proponer cualquier cambio.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'formulario_id': {'type': 'integer'},
                },
                'required': ['formulario_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_edicion',
            'description': ('Entrega cómo debe quedar un formulario existente. '
                            'La lista de campos debe ser COMPLETA y en el '
                            'orden final, no sólo los cambios.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'formulario_id': {'type': 'integer'},
                    'nombre':        {'type': 'string',
                                      'description': 'Sólo si cambia'},
                    'descripcion':   {'type': 'string',
                                      'description': 'Sólo si cambia'},
                    'campos': {
                        'type': 'array',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'accion': {'type': 'string',
                                           'enum': ['reusar', 'crear']},
                                'id':     {'type': 'integer'},
                                'nombre': {'type': 'string'},
                                'tipo':   {'type': 'string',
                                           'enum': sorted(TIPOS_PERMITIDOS)},
                                'opciones': {'type': 'array',
                                             'items': {'type': 'string'}},
                                'requerido': {'type': 'boolean'},
                            },
                            'required': ['accion'],
                        },
                    },
                },
                'required': ['formulario_id', 'campos'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'ver_campo',
            'description': ('Muestra un campo global y a cuánto afecta '
                            'cambiarlo: formularios que lo usan y registros '
                            'con datos. Úsala antes de proponer un cambio.'),
            'parameters': {
                'type': 'object',
                'properties': {'campo_id': {'type': 'integer'}},
                'required': ['campo_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_edicion_campo',
            'description': ('Entrega cómo debe quedar un campo global. Sólo '
                            'el nombre y las opciones; el tipo no se cambia.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'campo_id': {'type': 'integer'},
                    'nombre':   {'type': 'string',
                                 'description': 'Sólo si cambia'},
                    'opciones': {'type': 'array', 'items': {'type': 'string'},
                                 'description': ('Lista COMPLETA final, sólo '
                                                 'para campos de selección')},
                },
                'required': ['campo_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'ver_tipo_proyecto',
            'description': ('Muestra qué datos pide un tipo de proyecto. '
                            'Úsala antes de proponer un proyecto nuevo.'),
            'parameters': {
                'type': 'object',
                'properties': {'tipo_proyecto_id': {'type': 'integer'}},
                'required': ['tipo_proyecto_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'proponer_proyecto',
            'description': 'Entrega un proyecto nuevo, listo para crear.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'tipo_proyecto_id': {'type': 'integer'},
                    'nombre':           {'type': 'string'},
                    'fecha_inicio':     {'type': 'string',
                                         'description': 'AAAA-MM-DD'},
                    'fecha_fin':        {'type': 'string',
                                         'description': 'AAAA-MM-DD'},
                    'datos': {
                        'type': 'object',
                        'description': ('Valores del tipo, con el id del '
                                        'campo como llave.'),
                        'additionalProperties': True,
                    },
                    'formularios': {
                        'type': 'array',
                        'items': {'type': 'integer'},
                        'description': 'Ids de formularios a asignar',
                    },
                },
                'required': ['tipo_proyecto_id', 'nombre'],
            },
        },
    },
]

# Las de tableros y gráficos viven en su propio módulo: este archivo ya
# es largo y las dos mitades no comparten nada más que el ciclo.
HERRAMIENTAS += graficos.HERRAMIENTAS_BI

# ──────────────────────────── Herramientas ────────────────────────────

def buscar_campos(cursor, empresa_id, terminos):
    """Campos de la empresa que coincidan con alguno de los términos.

    El filtro por empresa va aquí, del lado del servidor. Es la frontera
    real: si alguien intenta convencer al modelo de mirar otra empresa,
    la consulta simplemente no se lo permite.
    """
    terminos = [t.strip() for t in (terminos or []) if t and t.strip()][:8]
    if not terminos:
        return []

    patrones = [f'%{t}%' for t in terminos]
    cursor.execute("""
        SELECT id, nombre, tipo, opciones
        FROM campos_globales
        WHERE empresa_id = %s
          AND objeto = 'formulario'
          AND nombre ILIKE ANY(%s)
        ORDER BY nombre
        LIMIT 60
    """, (empresa_id, patrones))

    return [{
        'id':       f[0],
        'nombre':   f[1],
        'tipo':     f[2],
        # Sólo las primeras: al modelo le basta para saber de qué va el
        # campo, y mandarle doscientas opciones es gastar contexto.
        'opciones': (f[3] or [])[:8] if isinstance(f[3], list) else [],
    } for f in cursor.fetchall()]


# ──────────────────────────── Validación ────────────────────────────

def validar_propuesta(cursor, empresa_id, cruda):
    """Normaliza y verifica la propuesta del modelo.

    Devuelve (propuesta, avisos). Levanta ValueError si es inservible.
    """
    avisos = []
    nombre = (cruda.get('nombre') or '').strip()
    if not nombre:
        raise ValueError('La propuesta no trae nombre de formulario.')

    campos_crudos = cruda.get('campos') or []
    if not campos_crudos:
        raise ValueError('La propuesta no trae campos.')
    if len(campos_crudos) > MAX_CAMPOS:
        raise ValueError(f'La propuesta trae más de {MAX_CAMPOS} campos.')

    # Qué campos existen hoy, para validar los reusados y para detectar
    # un "nuevo" que en realidad ya existe.
    cursor.execute("""
        SELECT id, nombre, tipo FROM campos_globales
        WHERE empresa_id = %s AND objeto = 'formulario'
    """, (empresa_id,))
    existentes = cursor.fetchall()
    por_id     = {c[0]: (c[1], c[2]) for c in existentes}
    por_nombre = {_clave_nombre(c[1]): (c[0], c[2]) for c in existentes}
    por_raiz   = {_raiz(c[1]): (c[0], c[2], c[1]) for c in existentes}

    campos = []
    vistos_id = set()
    vistos_nombre = set()

    for bruto in campos_crudos:
        accion    = (bruto.get('accion') or '').strip()
        requerido = bool(bruto.get('requerido'))

        if accion == 'reusar':
            cid = bruto.get('id')
            if cid not in por_id:
                avisos.append(f'Se descartó un campo reusado que no existe (id {cid}).')
                continue
            if cid in vistos_id:
                continue
            vistos_id.add(cid)
            campos.append({'accion': 'reusar', 'id': cid,
                           'nombre': por_id[cid][0], 'tipo': por_id[cid][1],
                           'requerido': requerido})
            continue

        if accion != 'crear':
            avisos.append('Se descartó un campo con acción desconocida.')
            continue

        nom = (bruto.get('nombre') or '').strip()
        tipo = (bruto.get('tipo') or '').strip()

        if not nom:
            avisos.append('Se descartó un campo nuevo sin nombre.')
            continue
        if tipo not in TIPOS_PERMITIDOS:
            avisos.append(f'Se descartó «{nom}»: el tipo «{tipo}» no existe en Bitácora.')
            continue

        clave = _clave_nombre(nom)

        # Red de seguridad contra la duplicación: si el modelo propuso
        # crear algo que ya existe con el mismo nombre, se reusa. Es el
        # error que más daño hace a la configuración de una empresa.
        if clave in por_nombre:
            cid, tipo_existente = por_nombre[clave]
            if cid not in vistos_id:
                vistos_id.add(cid)
                campos.append({'accion': 'reusar', 'id': cid,
                               'nombre': nom, 'tipo': tipo_existente,
                               'requerido': requerido})
                avisos.append(f'«{nom}» ya existía: se reutilizó en vez de crearlo.')
            continue

        # Último filtro: singular contra plural, acentos aparte.
        raiz = _raiz(nom)
        if raiz in por_raiz:
            cid, tipo_existente, nombre_existente = por_raiz[raiz]
            if cid not in vistos_id:
                vistos_id.add(cid)
                campos.append({'accion': 'reusar', 'id': cid,
                               'nombre': nombre_existente,
                               'tipo': tipo_existente,
                               'requerido': requerido})
                avisos.append(f'Se reutilizó «{nombre_existente}» en lugar de '
                              f'crear «{nom}»: parecen el mismo campo. Si no '
                              f'lo son, crea el tuyo desde Gestión de Campos.')
            continue

        if clave in vistos_nombre:
            continue
        vistos_nombre.add(clave)

        opciones = [str(o).strip() for o in (bruto.get('opciones') or [])
                    if str(o).strip()][:50]

        if tipo in TIPOS_CON_OPCIONES and not opciones:
            avisos.append(f'«{nom}» es de selección pero no trae opciones; '
                          f'habrá que agregarlas.')
        if tipo in TIPOS_CON_OPCIONES and opciones:
            avisos.append(f'Las opciones de «{nom}» son una sugerencia: revísalas.')

        campos.append({'accion': 'crear', 'nombre': nom, 'tipo': tipo,
                       'opciones': opciones, 'requerido': requerido})

    if not campos:
        raise ValueError('Ningún campo de la propuesta resultó válido.')

    propuesta = {
        'tipo':        'formulario',
        'nombre':      nombre[:120],
        'descripcion': (cruda.get('descripcion') or '').strip()[:300],
        'campos':      campos,
        'reusados':    sum(1 for c in campos if c['accion'] == 'reusar'),
        'nuevos':      sum(1 for c in campos if c['accion'] == 'crear'),
    }
    return propuesta, avisos


# Por encima de este número, la lista completa saldría cara en tokens y
# el modelo vuelve a depender de buscar_campos.
MAX_CATALOGO = 200


def _catalogo(cursor, empresa_id):
    """Campos y formularios que la empresa ya tiene, para el prompt.

    Mostrárselos enteros es más confiable que pedirle que busque: una
    búsqueda por subcadena no encuentra sinónimos, y el modelo tenía que
    adivinar con qué palabra buscar.
    """
    partes = []

    # ── Campos ──
    cursor.execute("""
        SELECT id, nombre, tipo FROM campos_globales
        WHERE empresa_id = %s AND objeto = 'formulario'
        ORDER BY nombre
        LIMIT %s
    """, (empresa_id, MAX_CATALOGO + 1))
    filas = cursor.fetchall()

    if not filas:
        partes.append('\n\nLa empresa todavía no tiene campos: todos los '
                      'que propongas serán nuevos.')
    elif len(filas) > MAX_CATALOGO:
        partes.append('\n\nLa empresa tiene demasiados campos para listarlos '
                      'aquí. Usa `buscar_campos` antes de proponer.')
    else:
        lineas = '\n'.join(f'{f[0]} · {f[1]} ({f[2]})' for f in filas)
        partes.append('\n\nCAMPOS QUE LA EMPRESA YA TIENE — reutiliza de aquí '
                      'siempre que haya algo equivalente:\n' + lineas)

    # ── Formularios ──
    # Los de Synchro quedan fuera: sus campos los controla la integración
    # y editarlos desde aquí rompería la correspondencia con Bentley.
    cursor.execute("""
        SELECT f.id, f.nombre
        FROM formularios f
        WHERE f.empresa_id = %s
          AND NOT EXISTS (
              SELECT 1 FROM synchro_formularios s
              WHERE s.formulario_id = f.id
          )
        ORDER BY f.nombre
        LIMIT %s
    """, (empresa_id, MAX_CATALOGO))
    forms = cursor.fetchall()

    if forms:
        lineas = '\n'.join(f'{f[0]} · {f[1]}' for f in forms)
        partes.append('\n\nFORMULARIOS QUE SE PUEDEN EDITAR:\n' + lineas)

    # ── Tipos de proyecto ──
    cursor.execute("""
        SELECT id, nombre FROM tipos_proyecto
        WHERE empresa_id = %s
        ORDER BY nombre
        LIMIT %s
    """, (empresa_id, MAX_CATALOGO))
    tipos = cursor.fetchall()

    if tipos:
        lineas = '\n'.join(f'{t[0]} · {t[1]}' for t in tipos)
        partes.append('\n\nTIPOS DE PROYECTO — un proyecto nuevo siempre '
                      'nace de uno de estos:\n' + lineas)
    else:
        partes.append('\n\nLa empresa no tiene tipos de proyecto definidos, '
                      'así que todavía no se pueden crear proyectos.')

    return ''.join(partes)


def ver_formulario(cursor, empresa_id, formulario_id):
    """Cómo está hoy un formulario. Sólo los que se pueden editar."""
    cursor.execute("""
        SELECT f.nombre, f.descripcion, f.campos
        FROM formularios f
        WHERE f.id = %s AND f.empresa_id = %s
          AND NOT EXISTS (
              SELECT 1 FROM synchro_formularios s
              WHERE s.formulario_id = f.id
          )
    """, (formulario_id, empresa_id))
    fila = cursor.fetchone()
    if not fila:
        return {'error': 'Ese formulario no existe, no es de tu empresa, o '
                         'viene de Synchro y no se puede editar aquí.'}

    referencias = fila[2] or []
    ids = [r['id'] for r in referencias
           if isinstance(r, dict) and 'id' in r and 'tipo' not in r]

    campos = []
    if ids:
        cursor.execute("""
            SELECT id, nombre, tipo FROM campos_globales
            WHERE id = ANY(%s) AND empresa_id = %s
        """, (ids, empresa_id))
        definiciones = {c[0]: c for c in cursor.fetchall()}
        requeridos = {r['id']: bool(r.get('requerido'))
                      for r in referencias
                      if isinstance(r, dict) and 'id' in r}
        # Se recorre 'ids' para conservar el orden del formulario.
        for cid in ids:
            d = definiciones.get(cid)
            if d:
                campos.append({'id': d[0], 'nombre': d[1], 'tipo': d[2],
                               'requerido': requeridos.get(cid, False)})

    return {'formulario_id': formulario_id, 'nombre': fila[0],
            'descripcion': fila[1], 'campos': campos}


def validar_edicion(cursor, empresa_id, cruda):
    """Verifica una edición y calcula qué cambia.

    Devuelve (propuesta, avisos). La propuesta trae el estado final más
    el detalle de qué se agrega y qué se quita, que es lo que el usuario
    necesita ver antes de confirmar.
    """
    try:
        formulario_id = int(cruda.get('formulario_id'))
    except (TypeError, ValueError):
        raise ValueError('Falta el formulario a editar.')

    actual = ver_formulario(cursor, empresa_id, formulario_id)
    if 'error' in actual:
        raise ValueError(actual['error'])

    propuesta, avisos = validar_propuesta(cursor, empresa_id, {
        'nombre':      (cruda.get('nombre') or actual['nombre']),
        'descripcion': (cruda.get('descripcion') if cruda.get('descripcion')
                        is not None else actual['descripcion']),
        'campos':      cruda.get('campos'),
    })

    antes   = {c['id'] for c in actual['campos']}
    despues = {c['id'] for c in propuesta['campos'] if c['accion'] == 'reusar'}

    quitados_ids = antes - despues
    quitados = [c for c in actual['campos'] if c['id'] in quitados_ids]

    # Cuántos registros perderían de vista cada campo que se quita. Es la
    # información que convierte una acción peligrosa en una informada.
    for campo in quitados:
        cursor.execute("""
            SELECT count(*) FROM respuestas_formulario
            WHERE formulario_id = %s AND respuestas ? %s
        """, (formulario_id, str(campo['id'])))
        campo['registros_afectados'] = cursor.fetchone()[0]

    propuesta['tipo']          = 'editar_formulario'
    propuesta['formulario_id'] = formulario_id
    propuesta['nombre_actual'] = actual['nombre']
    propuesta['quitados']      = quitados
    for campo in propuesta['campos']:
        campo['nuevo_en_formulario'] = (campo['accion'] == 'crear'
                                        or campo.get('id') not in antes)
    propuesta['agregados'] = sum(1 for c in propuesta['campos']
                                 if c['nuevo_en_formulario'])

    for campo in quitados:
        n = campo['registros_afectados']
        if n:
            avisos.append(f'Al quitar «{campo["nombre"]}», los datos ya '
                          f'registrados en {n} registro(s) dejan de verse. '
                          f'No se borran.')
        else:
            avisos.append(f'Se quita «{campo["nombre"]}».')

    return propuesta, avisos


def ver_campo(cursor, empresa_id, campo_id):
    """Un campo global y el alcance de cambiarlo."""
    cursor.execute("""
        SELECT id, nombre, tipo, opciones, configuracion
        FROM campos_globales
        WHERE id = %s AND empresa_id = %s AND objeto = 'formulario'
    """, (campo_id, empresa_id))
    fila = cursor.fetchone()
    if not fila:
        return {'error': 'Ese campo no existe o no es de tu empresa.'}

    # Los campos de Synchro los controla la integración: cambiarlos aquí
    # rompería la correspondencia con el formulario de Bentley.
    if (fila[4] or {}).get('origen') == 'synchro':
        return {'error': 'Ese campo viene de Synchro Control y no se puede '
                         'editar desde aquí.'}

    cursor.execute("""
        SELECT count(*) FROM formularios
        WHERE empresa_id = %s AND campos @> %s::jsonb
    """, (empresa_id, json.dumps([{'id': campo_id}])))
    formularios = cursor.fetchone()[0]

    cursor.execute("""
        SELECT count(*)
        FROM respuestas_formulario rf
        JOIN proyectos p ON p.id = rf.id_proyecto
        WHERE p.empresa_id = %s AND rf.respuestas ? %s
    """, (empresa_id, str(campo_id)))
    registros = cursor.fetchone()[0]

    return {'campo_id': fila[0], 'nombre': fila[1], 'tipo': fila[2],
            'opciones': fila[3] or [],
            'formularios_que_lo_usan': formularios,
            'registros_con_datos': registros}


def validar_edicion_campo(cursor, empresa_id, cruda):
    """Verifica el cambio de un campo global y calcula su impacto."""
    try:
        campo_id = int(cruda.get('campo_id'))
    except (TypeError, ValueError):
        raise ValueError('Falta el campo a editar.')

    actual = ver_campo(cursor, empresa_id, campo_id)
    if 'error' in actual:
        raise ValueError(actual['error'])

    avisos = []
    nombre_nuevo = (cruda.get('nombre') or '').strip() or actual['nombre']

    if nombre_nuevo != actual['nombre']:
        cursor.execute("""
            SELECT id, nombre FROM campos_globales
            WHERE empresa_id = %s AND objeto = 'formulario' AND id <> %s
        """, (empresa_id, campo_id))
        for otro_id, otro_nombre in cursor.fetchall():
            if _clave_nombre(otro_nombre) == _clave_nombre(nombre_nuevo):
                raise ValueError(f'Ya existe otro campo llamado '
                                 f'«{otro_nombre}». Usa otro nombre.')
        if actual['formularios_que_lo_usan'] > 1:
            avisos.append(f'El nombre cambia en los '
                          f'{actual["formularios_que_lo_usan"]} formularios '
                          f'que usan este campo, no sólo en uno.')

    # ── Opciones ──
    opciones_nuevas = actual['opciones']
    quitadas = []

    if cruda.get('opciones') is not None:
        if actual['tipo'] not in TIPOS_CON_OPCIONES:
            raise ValueError(f'«{actual["nombre"]}» es de tipo '
                             f'{actual["tipo"]} y no tiene opciones.')

        opciones_nuevas = [str(o).strip() for o in cruda['opciones']
                           if str(o).strip()][:50]
        if not opciones_nuevas:
            raise ValueError('Un campo de selección no puede quedarse sin '
                             'opciones.')

        antes = [_texto_opcion(o) for o in actual['opciones']]
        salen = [o for o in antes if o not in opciones_nuevas]

        for opcion in salen:
            # Cuenta tanto el caso de selección única (valor suelto) como
            # el de selección múltiple (arreglo).
            cursor.execute("""
                SELECT count(*)
                FROM respuestas_formulario rf
                JOIN proyectos p ON p.id = rf.id_proyecto
                WHERE p.empresa_id = %s
                  AND (rf.respuestas->>%s = %s
                       OR (jsonb_typeof(rf.respuestas->%s) = 'array'
                           AND rf.respuestas->%s ? %s))
            """, (empresa_id, str(campo_id), opcion,
                  str(campo_id), str(campo_id), opcion))
            n = cursor.fetchone()[0]
            quitadas.append({'opcion': opcion, 'registros': n})
            if n:
                avisos.append(f'La opción «{opcion}» se usa en {n} '
                              f'registro(s). Esos datos no se borran, pero la '
                              f'opción deja de poder escogerse.')

    if cruda.get('tipo'):
        avisos.append('El tipo no se cambia desde aquí: hacerlo dejaría '
                      'inservibles los datos ya registrados.')

    return {
        'tipo':          'editar_campo',
        'campo_id':      campo_id,
        'nombre':        nombre_nuevo,
        'nombre_actual': actual['nombre'],
        'tipo_campo':    actual['tipo'],
        'opciones':      opciones_nuevas,
        'opciones_actuales': [_texto_opcion(o) for o in actual['opciones']],
        'opciones_quitadas': quitadas,
        'formularios_que_lo_usan': actual['formularios_que_lo_usan'],
        'registros_con_datos':     actual['registros_con_datos'],
    }, avisos

def ver_tipo_proyecto(cursor, empresa_id, tipo_id):
    """Qué datos pide un tipo de proyecto."""
    cursor.execute("""
        SELECT nombre, descripcion, campos FROM tipos_proyecto
        WHERE id = %s AND empresa_id = %s
    """, (tipo_id, empresa_id))
    fila = cursor.fetchone()
    if not fila:
        return {'error': 'Ese tipo de proyecto no existe o no es de tu empresa.'}

    referencias = fila[2] or []
    ids = [r['id'] for r in referencias
           if isinstance(r, dict) and 'id' in r]
    requeridos = {r['id']: bool(r.get('requerido')) for r in referencias
                  if isinstance(r, dict) and 'id' in r}

    campos = []
    if ids:
        cursor.execute("""
            SELECT id, nombre, tipo, opciones, es_sistema
            FROM campos_globales
            WHERE id = ANY(%s) AND empresa_id = %s AND objeto = 'proyecto'
        """, (ids, empresa_id))
        definiciones = {c[0]: c for c in cursor.fetchall()}
        for cid in ids:          # el orden lo da el tipo, no la consulta
            d = definiciones.get(cid)
            if not d:
                continue
            campos.append({
                'id': d[0], 'nombre': d[1], 'tipo': d[2],
                'opciones': (d[3] or [])[:20] if isinstance(d[3], list) else [],
                # Se expone aparte: _mapear_sistema lo necesita para saber
                # cuáles puede llenar desde los parámetros de primer nivel.
                'es_sistema': bool(d[4]),
                # Los de sistema son obligatorios siempre, lo diga o no
                # la referencia del tipo.
                'requerido': bool(d[4]) or requeridos.get(cid, False),
            })

    return {'tipo_proyecto_id': tipo_id, 'nombre': fila[0],
            'descripcion': fila[1], 'campos': campos}


def validar_proyecto(cursor, empresa_id, cruda):
    """Verifica un proyecto propuesto.

    La validación de los valores es la MISMA de la API: mismos tipos,
    mismas reglas. Se importa en vez de reescribirla para que el agente
    y la API nunca difieran en qué consideran una fecha válida.

    Los errores se acumulan: devolverlos de a uno obliga al modelo a
    gastar una vuelta por cada campo mal puesto, y con tres o cuatro
    campos se agota el ciclo antes de acertar.
    """
    from api_publica import _normalizar, _valor_fecha, TIPOS_NO_ACEPTADOS

    avisos, errores = [], []

    try:
        tipo_id = int(cruda.get('tipo_proyecto_id'))
    except (TypeError, ValueError):
        raise ValueError('Falta el tipo de proyecto.')

    tipo = ver_tipo_proyecto(cursor, empresa_id, tipo_id)
    if 'error' in tipo:
        raise ValueError(tipo['error'])

    nombre = (cruda.get('nombre') or '').strip()
    if not nombre:
        raise ValueError('El proyecto necesita un nombre.')

    fechas = {}
    for clave in ('fecha_inicio', 'fecha_fin'):
        valor = (cruda.get(clave) or '').strip()
        if not valor:
            continue
        try:
            fechas[clave] = _valor_fecha(valor)
        except ValueError:
            errores.append(f'La {clave.replace("_", " ")} no tiene un '
                           f'formato de fecha válido (usa AAAA-MM-DD).')

    if (fechas.get('fecha_inicio') and fechas.get('fecha_fin')
            and fechas['fecha_inicio'] > fechas['fecha_fin']):
        errores.append('La fecha de inicio es posterior a la de fin.')

    # ── Los datos del tipo ──
    # Se indexa por id, por nombre y por raíz: el modelo manda el id casi
    # siempre, pero cuando el tipo tiene varios campos se le traspapelan
    # y manda el nombre. Rechazarlo por eso no ayuda a nadie.
    por_id    = {c['id']: c for c in tipo['campos']}
    por_clave = {_clave_nombre(c['nombre']): c for c in tipo['campos']}
    por_raiz  = {_raiz(c['nombre']): c for c in tipo['campos']}

    entrantes = _mapear_sistema(tipo['campos'], cruda, cruda.get('datos'))
    datos, detalle = {}, []

    for clave, valor in entrantes.items():
        campo = None
        try:
            campo = por_id.get(int(clave))
        except (TypeError, ValueError):
            pass
        if campo is None:
            campo = (por_clave.get(_clave_nombre(clave))
                     or por_raiz.get(_raiz(clave)))

        if campo is None:
            avisos.append(f'Se descartó «{clave}»: no corresponde a ningún '
                          f'campo de este tipo de proyecto.')
            continue
        if campo['tipo'] in TIPOS_NO_ACEPTADOS:
            avisos.append(f'«{campo["nombre"]}» es de tipo {campo["tipo"]} y '
                          f'hay que llenarlo desde la pantalla del proyecto.')
            continue
        if valor is None or valor == '' or valor == []:
            continue

        try:
            datos[str(campo['id'])] = _normalizar(
                {'tipo': campo['tipo'], 'opciones': campo['opciones'],
                 'configuracion': {}}, valor)
            detalle.append({'nombre': campo['nombre'],
                            'valor': str(datos[str(campo['id'])])[:120]})
        except ValueError as e:
            errores.append(f'«{campo["nombre"]}»: {e}')

    faltantes = [c for c in tipo['campos']
                 if c['requerido'] and c['tipo'] not in TIPOS_NO_ACEPTADOS
                 and str(c['id']) not in datos]
    if faltantes:
        # El mensaje le dice al modelo exactamente cómo reintentar. Un
        # «faltan datos» a secas lo deja adivinando y repitiendo la misma
        # llamada hasta agotar las vueltas.
        llaves = ', '.join(f'"{c["id"]}" ({c["nombre"]})' for c in faltantes)
        errores.append('Faltan datos obligatorios. Vuelve a llamar '
                       'proponer_proyecto poniéndolos DENTRO de «datos», '
                       'con el id como llave: ' + llaves + '.')

    if errores:
        raise ValueError(' '.join(errores))

    # ── Formularios a asignar ──
    pedidos = [int(f) for f in (cruda.get('formularios') or [])
               if str(f).isdigit()]
    formularios = []
    if pedidos:
        cursor.execute("""
            SELECT id, nombre FROM formularios
            WHERE empresa_id = %s AND id = ANY(%s)
        """, (empresa_id, pedidos))
        formularios = [{'id': f[0], 'nombre': f[1]} for f in cursor.fetchall()]
        if len(formularios) != len(set(pedidos)):
            avisos.append('Algún formulario indicado no es de tu empresa y '
                          'se descartó.')

    return {
        'tipo':             'proyecto',
        'tipo_proyecto_id': tipo_id,
        'tipo_nombre':      tipo['nombre'],
        'nombre':           nombre[:150],
        'fecha_inicio':     fechas.get('fecha_inicio'),
        'fecha_fin':        fechas.get('fecha_fin'),
        'datos':            datos,
        'detalle':          detalle,
        'formularios':      formularios,
    }, avisos

# ──────────────────────────── Conversación ────────────────────────────

def responder(cursor, empresa_id, historial):
    """Una vuelta del asistente.

    'historial' son los mensajes previos en formato OpenAI, incluidas las
    llamadas a herramientas de turnos anteriores. Devuelve
    (texto, propuesta, avisos, traza). La traza es lo que hay que guardar
    para que el turno siguiente no empiece a ciegas: sin ella el modelo
    pierde los ids del tipo de proyecto y vuelve a pedir lo que ya tiene.
    """
    from app import openai_client

    mensajes = [{'role': 'system',
                 'content': (INSTRUCCIONES
                             + graficos.INSTRUCCIONES_BI
                             + _catalogo(cursor, empresa_id)
                             + graficos.catalogo_bi(cursor, empresa_id))}]
    mensajes += _recortar_historial(historial)
    base = len(mensajes)

    def salir(texto, propuesta=None, avisos=None):
        return texto, propuesta, (avisos or []), _podar(
            _cerrar_traza(mensajes[base:]))

    ultimo_error = None

    for _ in range(MAX_VUELTAS):
        respuesta = openai_client.chat.completions.create(
            model=MODELO,
            messages=mensajes,
            tools=HERRAMIENTAS,
            temperature=0.2,
        )
        mensaje = respuesta.choices[0].message

        if not mensaje.tool_calls:
            return salir((mensaje.content or '').strip())

        # El historial que vuelve al modelo debe incluir su propia
        # llamada; si no, en la siguiente vuelta no sabe qué pidió.
        mensajes.append({
            'role': 'assistant',
            'content': mensaje.content,
            'tool_calls': [{
                'id': t.id,
                'type': 'function',
                'function': {'name': t.function.name,
                             'arguments': t.function.arguments},
            } for t in mensaje.tool_calls],
        })

        for llamada in mensaje.tool_calls:
            nombre = llamada.function.name
            try:
                args = json.loads(llamada.function.arguments or '{}')
            except json.JSONDecodeError:
                args = {}

            def responder_tool(payload):
                mensajes.append({
                    'role': 'tool',
                    'tool_call_id': llamada.id,
                    'content': json.dumps(payload, ensure_ascii=False),
                })

            if nombre == 'buscar_campos':
                responder_tool({'campos': buscar_campos(
                    cursor, empresa_id, args.get('terminos'))})

            elif nombre == 'ver_formulario':
                responder_tool(ver_formulario(cursor, empresa_id,
                                              args.get('formulario_id')))

            elif nombre == 'ver_campo':
                responder_tool(ver_campo(cursor, empresa_id,
                                         args.get('campo_id')))

            elif nombre == 'ver_tipo_proyecto':
                responder_tool(ver_tipo_proyecto(
                    cursor, empresa_id, args.get('tipo_proyecto_id')))

            elif nombre in ('proponer_formulario', 'proponer_edicion',
                            'proponer_edicion_campo', 'proponer_proyecto',
                            'proponer_campos'):
                print(f'[AGENTE] {nombre} args: '
                      f'{json.dumps(args, ensure_ascii=False)[:1500]}')
                try:
                    if nombre == 'proponer_formulario':
                        propuesta, avisos = validar_propuesta(
                            cursor, empresa_id, args)
                        texto = (f'Te propongo «{propuesta["nombre"]}» con '
                                 f'{len(propuesta["campos"])} campos: '
                                 f'{propuesta["reusados"]} que ya tenías y '
                                 f'{propuesta["nuevos"]} nuevos.')

                    elif nombre == 'proponer_edicion':
                        propuesta, avisos = validar_edicion(
                            cursor, empresa_id, args)
                        texto = (f'Te propongo dejar «{propuesta["nombre"]}» '
                                 f'con {len(propuesta["campos"])} campos.')

                    elif nombre == 'proponer_edicion_campo':
                        propuesta, avisos = validar_edicion_campo(
                            cursor, empresa_id, args)
                        texto = (f'Te propongo este cambio en '
                                 f'«{propuesta["nombre_actual"]}».')

                    elif nombre == 'proponer_proyecto':
                        propuesta, avisos = validar_proyecto(
                            cursor, empresa_id, args)
                        texto = f'Te propongo el proyecto «{propuesta["nombre"]}».'

                    else:   # proponer_campos
                        # Se reusa la misma validación con un nombre de
                        # relleno: las reglas de tipos y duplicados son
                        # idénticas.
                        propuesta, avisos = validar_propuesta(
                            cursor, empresa_id,
                            {'nombre': 'campos',
                             'campos': [dict(c, accion='crear')
                                        for c in (args.get('campos') or [])]})
                        propuesta['tipo'] = 'campos'
                        propuesta.pop('nombre', None)
                        if propuesta['nuevos'] == 0:
                            return salir('Todos esos campos ya existen en tu '
                                         'empresa, así que no hace falta '
                                         'crear ninguno.', None, avisos)
                        texto = (f'Te propongo crear {propuesta["nuevos"]} '
                                 f'campo'
                                 f'{"s" if propuesta["nuevos"] != 1 else ""}.')

                except ValueError as e:
                    # Se le devuelve el error al modelo para que corrija
                    # en la siguiente vuelta, en vez de fallar de plano.
                    ultimo_error = str(e)
                    print(f'[AGENTE] rechazo en {nombre}: {ultimo_error}')
                    responder_tool({'error': ultimo_error})
                    continue

                return salir(texto, propuesta, avisos)

            else:
                # Las herramientas de tableros y gráficos viven en otro
                # módulo. Se consultan aquí, al final: si tampoco son
                # suyas, entonces sí es una herramienta desconocida.
                manejado = graficos.ejecutar(cursor, empresa_id, nombre, args)

                if manejado is None:
                    responder_tool({'error': 'herramienta desconocida'})

                elif manejado[0] == 'tool':
                    # Consulta: el resultado vuelve al modelo y sigue.
                    responder_tool(manejado[1])

                else:
                    _, texto, propuesta, avisos_bi = manejado

                    if propuesta is None:
                        # Falló la validación: se le devuelve el error
                        # para que corrija en la siguiente vuelta.
                        ultimo_error = texto
                        print(f'[AGENTE] rechazo en {nombre}: {texto}')
                        responder_tool({'error': texto})
                    else:
                        print(f'[AGENTE] {nombre} args: '
                              f'{json.dumps(args, ensure_ascii=False)[:1500]}')
                        return salir(texto, propuesta, avisos_bi)
    # Agotadas las vueltas. Decirle al usuario qué falló concretamente
    # vale mucho más que un «no pude»: casi siempre puede corregirlo él.
    if ultimo_error:
        return salir(f'No pude completarlo. {ultimo_error}')
    return salir('No logré armar el formulario con lo que me diste. '
                 '¿Puedes describirlo de otra forma?')


# ──────────────────────── Creación confirmada ────────────────────────

def crear_desde_propuesta(cursor, empresa_id, user_id, propuesta):
    """Crea los campos nuevos y el formulario. Lo dispara el usuario.

    Es el único punto que escribe. Va todo en la misma transacción: o
    queda el formulario completo, o no queda nada a medias.
    """

    # Tableros y gráficos: el módulo devuelve None si la propuesta no es
    # suya, así que el resto de la función sigue igual.
    resultado_bi = graficos.crear(cursor, empresa_id, user_id, propuesta)
    if resultado_bi is not None:
        return resultado_bi

    # Campos sueltos: se crean y se acaba ahí, sin formulario.
    if propuesta.get('tipo') == 'campos':
        creados = 0
        for campo in propuesta.get('campos', []):
            if campo.get('accion') != 'crear':
                continue
            cursor.execute("""
                INSERT INTO campos_globales
                    (empresa_id, nombre, tipo, objeto, opciones, configuracion)
                VALUES (%s, %s, %s, 'formulario', %s::jsonb, '{}'::jsonb)
                RETURNING id
            """, (empresa_id, campo['nombre'], campo['tipo'],
                  json.dumps(campo.get('opciones') or [])))
            cursor.fetchone()
            creados += 1

        if not creados:
            raise ValueError('No quedó ningún campo nuevo por crear.')
        return {'tipo': 'campos', 'creados': creados}

    # Proyecto nuevo.
    if propuesta.get('tipo') == 'proyecto':
        # Se revalida el tipo: entre la propuesta y la confirmación
        # alguien pudo borrarlo desde Configuración.
        cursor.execute("""
            SELECT 1 FROM tipos_proyecto WHERE id = %s AND empresa_id = %s
        """, (propuesta['tipo_proyecto_id'], empresa_id))
        if not cursor.fetchone():
            raise ValueError('Ese tipo de proyecto ya no existe.')

        cursor.execute("""
            INSERT INTO proyectos
                (nombre_proyecto, fecha_inicio, fecha_fin,
                 tipo_proyecto_id, datos_tipo, user_id, empresa_id)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
            RETURNING id
        """, (propuesta['nombre'],
              propuesta.get('fecha_inicio'),
              propuesta.get('fecha_fin'),
              propuesta['tipo_proyecto_id'],
              json.dumps(propuesta.get('datos') or {}),
              user_id, empresa_id))
        proyecto_id = cursor.fetchone()[0]

        # Sin esta fila, quien creó el proyecto no lo ve en su lista.
        cursor.execute("""
            INSERT INTO proyecto_usuarios (id_proyecto, user_id, empresa_id)
            VALUES (%s, %s, %s)
        """, (proyecto_id, user_id, empresa_id))

        for formulario in propuesta.get('formularios') or []:
            # Se vuelve a comprobar la empresa: la lista viene de una
            # propuesta guardada, no de una consulta recién hecha.
            cursor.execute("""
                INSERT INTO proyecto_formularios
                    (proyecto_id, formulario_id, empresa_id)
                SELECT %s, f.id, %s
                FROM formularios f
                WHERE f.id = %s AND f.empresa_id = %s
            """, (proyecto_id, empresa_id, formulario['id'], empresa_id))

        return {'tipo': 'proyecto', 'proyecto_id': proyecto_id}

    # Cambio de un campo global.
    if propuesta.get('tipo') == 'editar_campo':
        campo_id = propuesta['campo_id']

        # Se revalida que siga siendo editable y que no sea de Synchro.
        cursor.execute("""
            SELECT 1 FROM campos_globales
            WHERE id = %s AND empresa_id = %s AND objeto = 'formulario'
              AND coalesce(configuracion->>'origen', '') <> 'synchro'
        """, (campo_id, empresa_id))
        if not cursor.fetchone():
            raise ValueError('Ese campo ya no se puede editar.')

        cursor.execute("""
            UPDATE campos_globales
            SET nombre = %s, opciones = %s::jsonb
            WHERE id = %s AND empresa_id = %s
        """, (propuesta['nombre'],
              json.dumps(propuesta.get('opciones') or []),
              campo_id, empresa_id))

        return {'tipo': 'campo', 'campo_id': campo_id}

    # Edición de un formulario existente.
    if propuesta.get('tipo') == 'editar_formulario':
        formulario_id = propuesta['formulario_id']

        # Se revalida que siga siendo editable: entre la propuesta y la
        # confirmación alguien pudo vincularlo a Synchro o borrarlo.
        cursor.execute("""
            SELECT 1 FROM formularios f
            WHERE f.id = %s AND f.empresa_id = %s
              AND NOT EXISTS (
                  SELECT 1 FROM synchro_formularios s
                  WHERE s.formulario_id = f.id
              )
        """, (formulario_id, empresa_id))
        if not cursor.fetchone():
            raise ValueError('Ese formulario ya no se puede editar.')

        referencias = []
        for campo in propuesta.get('campos', []):
            if campo['accion'] == 'reusar':
                referencias.append({'id': campo['id'],
                                    'requerido': bool(campo.get('requerido'))})
                continue
            cursor.execute("""
                INSERT INTO campos_globales
                    (empresa_id, nombre, tipo, objeto, opciones, configuracion)
                VALUES (%s, %s, %s, 'formulario', %s::jsonb, '{}'::jsonb)
                RETURNING id
            """, (empresa_id, campo['nombre'], campo['tipo'],
                  json.dumps(campo.get('opciones') or [])))
            referencias.append({'id': cursor.fetchone()[0],
                                'requerido': bool(campo.get('requerido'))})

        if not referencias:
            raise ValueError('El formulario quedaría sin campos.')

        cursor.execute("""
            UPDATE formularios
            SET nombre = %s, descripcion = %s, campos = %s::jsonb
            WHERE id = %s AND empresa_id = %s
        """, (propuesta['nombre'], propuesta.get('descripcion') or '',
              json.dumps(referencias), formulario_id, empresa_id))

        return {'tipo': 'formulario', 'formulario_id': formulario_id}

    referencias = []

    for campo in propuesta.get('campos', []):
        if campo['accion'] == 'reusar':
            # Se revalida contra la base: la propuesta estuvo guardada un
            # rato y alguien pudo borrar el campo mientras tanto.
            cursor.execute("""
                SELECT 1 FROM campos_globales
                WHERE id = %s AND empresa_id = %s
            """, (campo['id'], empresa_id))
            if not cursor.fetchone():
                continue
            referencias.append({'id': campo['id'],
                                'requerido': bool(campo.get('requerido'))})
            continue

        cursor.execute("""
            INSERT INTO campos_globales
                (empresa_id, nombre, tipo, objeto, opciones, configuracion)
            VALUES (%s, %s, %s, 'formulario', %s::jsonb, '{}'::jsonb)
            RETURNING id
        """, (empresa_id, campo['nombre'], campo['tipo'],
              json.dumps(campo.get('opciones') or [])))
        referencias.append({'id': cursor.fetchone()[0],
                            'requerido': bool(campo.get('requerido'))})

    if not referencias:
        raise ValueError('No quedó ningún campo válido para crear el formulario.')

    cursor.execute("""
        INSERT INTO formularios (empresa_id, nombre, descripcion, campos)
        VALUES (%s, %s, %s, %s::jsonb)
        RETURNING id
    """, (empresa_id, propuesta['nombre'],
          propuesta.get('descripcion') or '', json.dumps(referencias)))

    return {'tipo': 'formulario', 'formulario_id': cursor.fetchone()[0]}

# ══════════════════════════════════════════════════════════════════════
#  Endpoints — autenticados por sesión, sólo administradores.
# ══════════════════════════════════════════════════════════════════════

agente_bp = Blueprint('agente_bp', __name__, url_prefix='/api/agente')

# Tope por conversación: evita que alguien lo use como chat general y
# que el historial crezca hasta encarecer cada llamada.
MAX_MENSAJES_CONVERSACION = 40


def _solo_admin():
    if 'user_id' not in session or session.get('user_rol') != 'admin':
        return jsonify({'success': False,
                        'error': 'Solo los administradores pueden usar el '
                                 'asistente de formularios.'}), 403
    return None


# Una conversación abierta no caduca sola: el usuario vuelve a los tres
# días y retoma un hilo cuyo contexto ya no recuerda. Pasado este tiempo
# sin mensajes, se cierra y se empieza limpio.
HORAS_INACTIVIDAD = 12


def _conversacion_activa(cursor, empresa_id, user_id, crear=True):
    """La conversación abierta del usuario, o una nueva.

    Primero se cierran las que llevan demasiado tiempo quietas: arrastrar
    el contexto de ayer hace que el agente responda a lo que ya no se le
    está preguntando, y ahora además arrastra las trazas de herramientas.
    """
    cursor.execute("""
        UPDATE agente_conversaciones c
        SET cerrado_en = now()
        WHERE c.empresa_id = %s AND c.user_id = %s AND c.cerrado_en IS NULL
          AND coalesce(
                (SELECT max(m.creado_en) FROM agente_mensajes m
                 WHERE m.conversacion_id = c.id),
                c.creado_en
              ) < now() - (%s || ' hours')::interval
    """, (empresa_id, user_id, HORAS_INACTIVIDAD))

    cursor.execute("""
        SELECT id FROM agente_conversaciones
        WHERE empresa_id = %s AND user_id = %s AND cerrado_en IS NULL
        ORDER BY creado_en DESC
        LIMIT 1
    """, (empresa_id, user_id))
    fila = cursor.fetchone()
    if fila:
        return fila[0]
    if not crear:
        return None

    cursor.execute("""
        INSERT INTO agente_conversaciones (empresa_id, user_id)
        VALUES (%s, %s) RETURNING id
    """, (empresa_id, user_id))
    return cursor.fetchone()[0]


def _mensajes(cursor, conversacion_id):
    cursor.execute("""
        SELECT id, rol, contenido, propuesta, creado_en, traza
        FROM agente_mensajes
        WHERE conversacion_id = %s
        ORDER BY creado_en, id
    """, (conversacion_id,))
    return cursor.fetchall()

def _turno(cursor, empresa_id, user_id, texto_usuario):
    """Un intercambio completo: guarda, consulta al agente y guarda.

    Lo usan el envío de un mensaje y la carga de un archivo: sin esto, la
    lógica quedaría duplicada en dos sitios y se desincronizaría.
    """
    conv_id = _conversacion_activa(cursor, empresa_id, user_id)
    previos = _mensajes(cursor, conv_id)

    if len(previos) >= MAX_MENSAJES_CONVERSACION:
        raise ValueError('Esta conversación ya está muy larga. '
                         'Empieza una nueva para seguir.')

    cursor.execute("""
        INSERT INTO agente_mensajes (conversacion_id, rol, contenido)
        VALUES (%s, 'usuario', %s)
    """, (conv_id, texto_usuario))

    # La traza se intercala ANTES del texto del asistente: así el modelo
    # vuelve a ver qué herramientas llamó y qué le respondieron. Sin esto
    # cada turno arranca de cero y repite preguntas ya contestadas.
    historial = []
    for f in previos:
        if f[1] == 'usuario':
            historial.append({'role': 'user', 'content': f[2] or ''})
            continue
        historial.extend(_cerrar_traza(f[5] or []))
        historial.append({'role': 'assistant', 'content': f[2] or ''})

    historial.append({'role': 'user', 'content': texto_usuario})

    respuesta, propuesta, avisos, traza = responder(cursor, empresa_id,
                                                    historial)

    cursor.execute("""
        INSERT INTO agente_mensajes
            (conversacion_id, rol, contenido, propuesta, traza)
        VALUES (%s, 'asistente', %s, %s::jsonb, %s::jsonb)
        RETURNING id
    """, (conv_id, respuesta,
          json.dumps(propuesta) if propuesta else None,
          json.dumps(traza) if traza else None))
    mensaje_id = cursor.fetchone()[0]

    if not previos:
        cursor.execute("""
            UPDATE agente_conversaciones SET titulo = %s
            WHERE id = %s AND titulo IS NULL
        """, (texto_usuario[:80], conv_id))

    return {'conversacion_id': conv_id, 'mensaje_id': mensaje_id,
            'contenido': respuesta, 'propuesta': propuesta, 'avisos': avisos}

@agente_bp.route('/conversacion', methods=['GET'])
def obtener_conversacion():
    """Historial de la conversación abierta. Si no hay, devuelve vacío."""
    error = _solo_admin()
    if error:
        return error

    from app import db_connection
    empresa_id = session.get('empresa_id')
    user_id    = session.get('user_id')

    try:
        with db_connection() as (conn, cursor):
            conv_id = _conversacion_activa(cursor, empresa_id, user_id,
                                           crear=False)
            filas = _mensajes(cursor, conv_id) if conv_id else []
    except Exception as e:
        print(f'[AGENTE] Error cargando la conversación: {e}')
        return jsonify({'success': False,
                        'error': 'No se pudo cargar la conversación.'}), 500

    return jsonify({
        'success': True,
        'conversacion_id': conv_id,
        'mensajes': [{
            'id':        f[0],
            'rol':       f[1],
            'contenido': f[2],
            'propuesta': f[3],
            'creado_en': f[4].strftime('%H:%M') if f[4] else None,
        } for f in filas],
    })


@agente_bp.route('/nueva', methods=['POST'])
def nueva_conversacion():
    """Cierra la conversación actual para empezar de cero."""
    error = _solo_admin()
    if error:
        return error

    from app import db_connection
    try:
        with db_connection() as (conn, cursor):
            cursor.execute("""
                UPDATE agente_conversaciones SET cerrado_en = now()
                WHERE empresa_id = %s AND user_id = %s AND cerrado_en IS NULL
            """, (session.get('empresa_id'), session.get('user_id')))
    except Exception as e:
        print(f'[AGENTE] Error cerrando la conversación: {e}')
        return jsonify({'success': False, 'error': 'No se pudo reiniciar.'}), 500

    return jsonify({'success': True})


@agente_bp.route('/mensaje', methods=['POST'])
def enviar_mensaje():
    """Guarda el mensaje del usuario y devuelve la respuesta del asistente."""
    error = _solo_admin()
    if error:
        return error

    from app import db_connection
    texto = ((request.get_json(silent=True) or {}).get('texto') or '').strip()
    if not texto:
        return jsonify({'success': False, 'error': 'Escribe algo.'}), 400
    if len(texto) > 2000:
        return jsonify({'success': False,
                        'error': 'El mensaje es demasiado largo.'}), 400

    empresa_id = session.get('empresa_id')
    user_id    = session.get('user_id')

    try:
        with db_connection() as (conn, cursor):
            resultado = _turno(cursor, empresa_id, user_id, texto)
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception:
        import traceback
        print('[AGENTE] Error atendiendo el mensaje:')
        traceback.print_exc()
        return jsonify({'success': False,
                        'error': 'El asistente no pudo responder. '
                                 'Intenta de nuevo.'}), 500

    return jsonify(dict({'success': True}, **resultado))

@agente_bp.route('/archivo', methods=['POST'])
def subir_archivo():
    """Lee un formato y responde con la propuesta de formulario."""
    error = _solo_admin()
    if error:
        return error

    from app import db_connection
    from lectores_archivo import leer, ArchivoNoSoportado

    archivo = request.files.get('archivo')
    if not archivo or not archivo.filename:
        return jsonify({'success': False,
                        'error': 'No llegó ningún archivo.'}), 400

    nombre = archivo.filename[:150]

    try:
        lectura = leer(nombre, archivo.read())
    except ArchivoNoSoportado as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception:
        import traceback
        print('[AGENTE] Error leyendo el archivo:')
        traceback.print_exc()
        return jsonify({'success': False,
                        'error': 'No se pudo procesar el archivo.'}), 500

    try:
        detectado = leer_archivo(nombre, lectura)
    except Exception:
        import traceback
        print('[AGENTE] Error interpretando el archivo:')
        traceback.print_exc()
        return jsonify({'success': False,
                        'error': 'No se pudo interpretar el contenido del '
                                 'archivo.'}), 500

    # Entra a la conversación como mensaje del usuario: es lo que él
    # mostró, y así puede corregirlo escribiendo en vez de volver a subir
    # el archivo.
    texto = (f'[Archivo: {nombre}]\n\n'
             f'Campos detectados en el formato:\n{detectado}\n\n'
             f'Arma un formulario con esto.')

    try:
        with db_connection() as (conn, cursor):
            resultado = _turno(cursor, session.get('empresa_id'),
                               session.get('user_id'), texto)
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception:
        import traceback
        print('[AGENTE] Error atendiendo el archivo:')
        traceback.print_exc()
        return jsonify({'success': False,
                        'error': 'El asistente no pudo responder.'}), 500

    resultado['avisos'] = (lectura.get('avisos') or []) + \
                          (resultado.get('avisos') or [])
    resultado['lectura'] = texto

    return jsonify(dict({'success': True}, **resultado))

@agente_bp.route('/crear', methods=['POST'])
def crear_formulario():
    """Confirma una propuesta: crea o modifica lo que el agente propuso."""
    error = _solo_admin()
    if error:
        return error

    from app import db_connection
    mensaje_id = (request.get_json(silent=True) or {}).get('mensaje_id')
    if not mensaje_id:
        return jsonify({'success': False, 'error': 'Falta la propuesta.'}), 400

    empresa_id = session.get('empresa_id')

    try:
        with db_connection() as (conn, cursor):
            # La propuesta se lee de la base, no de lo que mande el
            # navegador: así nadie puede alterarla en el camino.
            cursor.execute("""
                SELECT m.propuesta
                FROM agente_mensajes m
                JOIN agente_conversaciones c ON c.id = m.conversacion_id
                WHERE m.id = %s AND c.empresa_id = %s AND c.user_id = %s
            """, (mensaje_id, empresa_id, session.get('user_id')))
            fila = cursor.fetchone()

            if not fila or not fila[0]:
                return jsonify({'success': False,
                                'error': 'Esa propuesta no existe.'}), 404

            try:
                resultado = crear_desde_propuesta(cursor, empresa_id,
                                                  session.get('user_id'),
                                                  fila[0])
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400

    except Exception as e:
        import traceback
        print('[AGENTE] Error creando el formulario:')
        traceback.print_exc()
        return jsonify({'success': False,
                        'error': 'No se pudo crear el formulario.'}), 500

    # Fuera de la transacción: el aviso no puede afectar a lo que ya se
    # guardó, y el proyecto tiene que existir antes de anunciarlo.
    if resultado.get('tipo') == 'proyecto':
        try:
            from webhooks import lanzar_evento
            lanzar_evento('proyecto.creado', empresa_id,
                          proyecto_id=resultado['proyecto_id'],
                          user_id=session.get('user_id'))
        except Exception as e:
            print(f'[AGENTE] No se pudo lanzar el webhook: {e}')

    return jsonify(dict({'success': True}, **resultado))